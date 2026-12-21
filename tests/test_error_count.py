import csv
import json
import sys
import types

import pytest

from phishpipe import error_count
from phishpipe.error_count import COUNTS_FILE, SUMMARY_FILE, count_errors, prepare, run
from phishpipe.text_table import TextRow, table_file, write_jsonl

TEXTS = {
    "Q0": "Dear costumer, your acount was lockd. Plese login at {{URL_1}} now.",
    "Q1": "Dear customer, your account was locked. Please log in at {{URL_1}} now.",
    "Q2": "Dear Customer, your account has been locked. Please log in at {{URL_1}} today.",
}
TYPOS = {"costumer", "acount", "lockd", "Plese"}


def fake_check(text: str) -> list[tuple[str, str, str]]:
    """Stands in for LanguageTool: TYPOS per known typo, GRAMMAR for 'login at'."""
    found = [w.strip(",.") for w in text.split()]
    hits = [("TYPOS", "MORFOLOGIK_RULE_EN_US", w) for w in found if w in TYPOS]
    if "login at" in text:
        hits.append(("GRAMMAR", "SOME_RULE", "login at"))
    return hits


def make_tables(tmp_path, missing_q2: bool = False):
    for level, text in TEXTS.items():
        rows = [TextRow("a" * 64, level, "html", text, ["http://example.com/x"])]
        if not (missing_q2 and level == "Q2"):
            rows.append(TextRow("b" * 64, level, "plain", text, ["http://example.com/y"]))
        write_jsonl(table_file(tmp_path, level), rows)


def test_each_placeholder_becomes_its_own_url():
    out = prepare("Go to {{URL_1}} {{URL_12}}.")
    assert out == "Go to https://example.com/1 https://example.com/12."


@pytest.mark.parametrize(
    ("rule", "marked", "ignored"),
    [
        ("MORFOLOGIK_RULE_EN_US", "USAA", True),
        ("MORFOLOGIK_RULE_EN_US", "PayPal", True),
        ("MORFOLOGIK_RULE_EN_US", "9000321", True),
        ("MORFOLOGIK_RULE_EN_US", "user@example.com", True),
        ("MORFOLOGIK_RULE_EN_US", "acount", False),
        ("MORFOLOGIK_RULE_EN_US", "Plese", False),
        ("MORFOLOGIK_RULE_EN_US", "A", False),
        ("UPPERCASE_SENTENCE_START", "USAA", False),
    ],
)
def test_names_acronyms_and_codes(rule, marked, ignored):
    assert error_count.is_name_or_code(rule, marked) is ignored


def test_ignored_hits_are_kept_as_raw_count():
    def check(text):
        rule = "MORFOLOGIK_RULE_EN_US"
        return [("TYPOS", rule, "USAA"), ("TYPOS", rule, "acount")]

    [count] = count_errors({"Q0": {"a": "x"}}, check)
    assert (count.errors, count.ignored) == (1, 1)


def test_checker_never_sees_placeholders():
    seen = []
    count_errors({"Q0": {"a": TEXTS["Q0"]}}, lambda t: seen.append(t) or [])
    assert "{{URL_" not in seen[0]


def test_run_counts_per_level_and_writes_files(tmp_path):
    make_tables(tmp_path)
    summary = run(tmp_path, fake_check)
    levels = summary["levels"]

    assert levels["Q0"]["mails"] == 2
    assert levels["Q0"]["errors"] == 10  # 2 mails x (4 typos + 1 grammar)
    assert levels["Q1"]["errors"] == 0
    assert levels["Q0"]["words"] == 2 * 10  # placeholder not counted
    assert levels["Q0"]["per_100_words"] == round(100 * 10 / 20, 2)
    assert levels["Q0"]["categories_per_100_words"] == {
        "TYPOS": round(100 * 8 / 20, 2),
        "GRAMMAR": round(100 * 2 / 20, 2),
    }
    assert levels["Q0"]["errors_all"] == 10
    assert levels["Q2"]["mails_without_errors"] == 2
    assert summary["languagetool_version"] == "6.6"

    rows = list(csv.DictReader((tmp_path / COUNTS_FILE).open(encoding="utf-8")))
    assert len(rows) == 6
    assert set(rows[0]) == {
        "hash", "source", "year", "level", "words", "errors", "ignored_name_or_code",
        "GRAMMAR", "TYPOS",
    }
    assert {r["year"] for r in rows} == {"unknown"}  # no metadata table given
    saved = json.loads((tmp_path / SUMMARY_FILE).read_text(encoding="utf-8"))
    assert saved["levels"] == levels


def write_metadata(path, rows):
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["source", "year", "hash"])
        writer.writerows(rows)


def test_results_per_year(tmp_path):
    make_tables(tmp_path)
    metadata = tmp_path / "metadata.csv"
    write_metadata(
        metadata, [["phishing-2015", "2015", "a" * 64], ["phishing-2017", "2016", "b" * 64]]
    )
    summary = run(tmp_path, fake_check, metadata)

    assert list(summary["by_year"]) == ["2015", "2016"]  # year from the Date header, not the file
    for year in ("2015", "2016"):
        assert summary["by_year"][year]["Q0"]["mails"] == 1
        assert summary["by_year"][year]["Q0"]["errors"] == 5
        assert summary["by_year"][year]["Q1"]["errors"] == 0
    assert summary["levels"]["Q0"]["mails"] == 2  # total stays

    rows = list(csv.DictReader((tmp_path / COUNTS_FILE).open(encoding="utf-8")))
    origin = {(r["hash"][0], r["source"], r["year"]) for r in rows}
    assert origin == {("a", "phishing-2015", "2015"), ("b", "phishing-2017", "2016")}


def test_mail_missing_from_metadata_is_unknown(tmp_path):
    make_tables(tmp_path)
    metadata = tmp_path / "metadata.csv"
    write_metadata(metadata, [["phishing-2015", "2015", "a" * 64]])
    by_year = run(tmp_path, fake_check, metadata)["by_year"]
    assert {year: by_year[year]["Q0"]["mails"] for year in by_year} == {"2015": 1, "unknown": 1}


def test_only_mails_with_all_three_levels_are_counted(tmp_path):
    make_tables(tmp_path, missing_q2=True)
    levels = run(tmp_path, fake_check)["levels"]
    assert [levels[lv]["mails"] for lv in ("Q0", "Q1", "Q2")] == [1, 1, 1]


def test_output_has_no_mail_text(tmp_path):
    make_tables(tmp_path)
    run(tmp_path, fake_check)
    out = (tmp_path / COUNTS_FILE).read_text(encoding="utf-8") + (
        tmp_path / SUMMARY_FILE
    ).read_text(encoding="utf-8")
    assert "costumer" not in out and "account" not in out


def test_language_tool_is_local_and_pinned(monkeypatch):
    calls = {}

    class FakeTool:
        def __init__(self, language, **kwargs):
            calls["language"], calls["kwargs"] = language, kwargs

        def check(self, text):
            return [types.SimpleNamespace(category="TYPOS", rule_id="R", offset=0, error_length=1)]

        def close(self):
            calls["closed"] = True

    fake_module = types.SimpleNamespace(LanguageTool=FakeTool)
    monkeypatch.setitem(sys.modules, "language_tool_python", fake_module)
    with error_count.language_tool() as check:
        assert check("xy") == [("TYPOS", "R", "x")]
    assert calls["language"] == "en-US"
    assert calls["kwargs"] == {"language_tool_download_version": "6.6"}  # no remote_server
    assert calls["closed"]


def test_clear_message_if_not_installed(monkeypatch):
    monkeypatch.setitem(sys.modules, "language_tool_python", None)
    with pytest.raises(ImportError, match=r"pip install -e \.\[quality\]"):
        with error_count.language_tool():
            pass
