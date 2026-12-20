import csv
import json
from dataclasses import replace
from pathlib import Path

import pytest

from phishpipe.config import Q0Filter, load_config
from phishpipe.text_table import (
    TextRow,
    build_q0,
    read_text_rows,
    rejected_file,
    table_file,
    write_jsonl,
)
from phishpipe.urls import unmask_urls

FIXTURES = Path(__file__).parent / "fixtures"

HEAD = (
    "From: Sender <sender@example.com>\n"
    "To: Recipient <recipient@example.com>\n"
    "Subject: Test\n"
    "Date: Tue, 03 Mar 2015 10:00:00 +0000\n"
    "MIME-Version: 1.0\n"
)


@pytest.fixture
def config(tmp_path):
    return replace(
        load_config(),
        interim_dir=tmp_path / "interim",
        processed_dir=tmp_path / "processed",
        metadata_file=tmp_path / "processed" / "metadata.csv",
        texts_dir=tmp_path / "processed" / "texts",
        q0_filter=Q0Filter(min_words=1, min_english_confidence=0.5),
    )


def english(text: str) -> float:
    """Stands in for lingua: every text counts as English."""
    return 1.0


def fake_hash(char: str) -> str:
    return char * 64


def setup_mails(config, mails: dict[str, bytes | None]) -> None:
    """mails: hash -> eml bytes, or None for a row without a file."""
    config.interim_dir.mkdir(parents=True)
    config.metadata_file.parent.mkdir(parents=True)
    with config.metadata_file.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["source", "year", "hash"])
        writer.writeheader()
        for digest, data in mails.items():
            writer.writerow({"source": "test", "year": 2015, "hash": digest})
            if data is not None:
                (config.interim_dir / f"{digest}.eml").write_bytes(data)


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_build_q0_rows_and_rejects(config):
    setup_mails(
        config,
        {
            fake_hash("a"): (FIXTURES / "html_only.eml").read_bytes(),
            fake_hash("b"): (FIXTURES / "plain_urls.eml").read_bytes(),
            fake_hash("c"): (HEAD + "Content-Type: text/plain\n\n   \n").encode(),
            fake_hash("d"): None,
            fake_hash("e"): (HEAD + "Content-Type: text/plain\n\nSee {{URL_1}}\n").encode(),
        },
    )
    counts = build_q0(config, english)

    assert counts["read"] == 5
    assert counts["written"] == 2
    assert counts["written_html"] == 1
    assert counts["written_plain"] == 1
    assert counts["no_text"] == 1
    assert counts["missing_file"] == 1
    assert counts["placeholder_conflict"] == 1

    rows = list(read_text_rows(table_file(config.texts_dir, "Q0")))
    assert [r.hash for r in rows] == [fake_hash("a"), fake_hash("b")]
    assert rows[0] == TextRow(
        fake_hash("a"), "Q0", "html", "Click here ({{URL_1}}).", ["http://example.com/x"]
    )
    assert rows[1].text_source == "plain"
    assert "https://secure.example.com/login" in unmask_urls(rows[1].text, rows[1].urls)

    rejected = read_jsonl(rejected_file(config.texts_dir, "Q0"))
    assert [(r["hash"][0], r["reason"]) for r in rejected] == [
        ("c", "no_text"),
        ("d", "missing_file"),
        ("e", "placeholder_conflict"),
    ]


def test_rerun_replaces_file_and_gives_same_result(config):
    setup_mails(config, {fake_hash("a"): (FIXTURES / "html_only.eml").read_bytes()})
    build_q0(config, english)
    first = table_file(config.texts_dir, "Q0").read_bytes()
    build_q0(config, english)
    assert table_file(config.texts_dir, "Q0").read_bytes() == first
    assert len(first.splitlines()) == 1


def test_rejected_log_has_no_mail_content(config):
    setup_mails(config, {fake_hash("c"): (HEAD + "Content-Type: text/plain\n\n...\n").encode()})
    build_q0(config, english)
    raw = rejected_file(config.texts_dir, "Q0").read_text(encoding="utf-8")
    assert "..." not in raw
    assert set(json.loads(raw)) == {"hash", "level", "reason", "detail", "run_id"}


def test_jsonl_keeps_newlines_quotes_and_unicode(tmp_path):
    path = tmp_path / "t.jsonl"
    row = TextRow("h", "Q0", "plain", 'Line one\nGrüße, "quoted" €5, a,b', ["http://example.com/a"])
    write_jsonl(path, [row])
    assert len(path.read_text(encoding="utf-8").splitlines()) == 1
    assert "Grüße" in path.read_text(encoding="utf-8")
    assert list(read_text_rows(path)) == [row]


def test_old_file_untouched_if_writing_fails(tmp_path):
    path = tmp_path / "t.jsonl"
    path.write_text("old\n", encoding="utf-8")

    def broken_rows():
        yield TextRow("h", "Q0", "plain", "text", [])
        raise RuntimeError("stop")

    with pytest.raises(RuntimeError):
        write_jsonl(path, broken_rows())
    assert path.read_text(encoding="utf-8") == "old\n"



def test_short_and_non_english_texts_are_rejected(config):
    config = replace(config, q0_filter=Q0Filter(min_words=4, min_english_confidence=0.5))
    body = {
        "a": "Please confirm your account at {{URL_1}} today.",
        "b": "Click {{URL_1}} now",
        "c": "Bitte bestaetigen Sie Ihr Konto noch heute hier.",
    }
    setup_mails(
        config,
        {
            fake_hash(k): (HEAD + f"Content-Type: text/plain\n\n{v.replace('{{URL_1}}', 'http://example.com/x')}\n").encode()
            for k, v in body.items()
        },
    )
    counts = build_q0(config, lambda text: 0.1 if "Bitte" in text else 0.9)

    assert counts["written"] == 1
    rejected = read_jsonl(rejected_file(config.texts_dir, "Q0"))
    assert [(r["hash"][0], r["reason"]) for r in rejected] == [
        ("b", "too_short"),
        ("c", "not_english"),
    ]
    assert rejected[0]["detail"] == "words=2"
    assert rejected[1]["detail"].startswith("confidence=0.10 share=")
