"""Text table: one JSONL file per level, one row per mail. Builds the Q0 rows.

Row fields: hash, level, text_source, text (with {{URL_n}}), urls, run_id (None for Q0).
Rejected mails go to <level>_rejected.jsonl with hash, reason and detail, never content.
Q0 also rejects texts that are too short or not English (see language.py).
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from dataclasses import asdict, dataclass
from email import message_from_bytes
from pathlib import Path

from phishpipe.config import DEFAULT_CONFIG, Config, load_config
from phishpipe.integrity import check_rewrite
from phishpipe.language import check_language, lingua_english_confidence
from phishpipe.mail_text import NO_TEXT, extract_mail_text
from phishpipe.urls import PlaceholderConflictError

log = logging.getLogger(__name__)

LEVEL_Q0 = "Q0"
MISSING_FILE = "missing_file"
PLACEHOLDER_CONFLICT = "placeholder_conflict"


@dataclass(frozen=True)
class TextRow:
    hash: str
    level: str
    text_source: str
    text: str
    urls: list[str]
    run_id: str | None = None


@dataclass(frozen=True)
class Rejected:
    hash: str
    level: str
    reason: str
    detail: str = ""
    run_id: str | None = None


def table_file(texts_dir: Path, level: str) -> Path:
    return texts_dir / f"{level.lower()}.jsonl"


def rejected_file(texts_dir: Path, level: str) -> Path:
    return texts_dir / f"{level.lower()}_rejected.jsonl"


def write_jsonl(path: Path, rows: Iterable[TextRow | Rejected]) -> None:
    """Write all rows to a new file. The old file is replaced only when all is written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(asdict(row), ensure_ascii=False) + "\n")
    tmp.replace(path)


def append_jsonl(path: Path, row: TextRow | Rejected | dict) -> None:
    """Append one row and flush, so a stopped run keeps every finished row."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = row if isinstance(row, dict) else asdict(row)
    with path.open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(data, ensure_ascii=False) + "\n")
        f.flush()


def read_hashes(path: Path) -> set[str]:
    """Hashes of all rows in a JSONL file (empty set if the file does not exist)."""
    if not path.exists():
        return set()
    with path.open(encoding="utf-8") as f:
        return {json.loads(line)["hash"] for line in f if line.strip()}


def read_text_rows(path: Path) -> Iterator[TextRow]:
    with path.open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield TextRow(**json.loads(line))


def _read_hashes(metadata_file: Path) -> list[str]:
    with metadata_file.open(newline="", encoding="utf-8") as f:
        return [row["hash"] for row in csv.DictReader(f)]


def build_q0(
    config: Config,
    english_confidence: Callable[[str], float] = lingua_english_confidence,
) -> Counter:
    """Build the Q0 rows for every mail in the metadata table. Returns counts."""
    rows: list[TextRow] = []
    rejected: list[Rejected] = []
    counts: Counter = Counter()

    def reject(digest: str, reason: str, detail: str = "") -> None:
        rejected.append(Rejected(digest, LEVEL_Q0, reason, detail))
        counts[reason] += 1
        log.warning("reject %s: %s %s", digest[:12], reason, detail)

    for digest in _read_hashes(config.metadata_file):
        counts["read"] += 1
        path = config.interim_dir / f"{digest}.eml"
        if not path.exists():
            reject(digest, MISSING_FILE)
            continue
        try:
            mail = extract_mail_text(message_from_bytes(path.read_bytes()))
        except PlaceholderConflictError:
            reject(digest, PLACEHOLDER_CONFLICT)
            continue
        if mail is None:
            reject(digest, NO_TEXT)
            continue
        check = check_rewrite(mail.text, mail.urls)
        if not check.ok:
            reject(digest, check.reason, check.detail)
            continue
        f = config.q0_filter
        reason, detail = check_language(
            mail.text, f.min_words, f.min_english_confidence, english_confidence
        )
        if reason:
            reject(digest, reason, detail)
            continue
        rows.append(TextRow(digest, LEVEL_Q0, mail.source, mail.text, mail.urls))
        counts[f"written_{mail.source}"] += 1

    write_jsonl(table_file(config.texts_dir, LEVEL_Q0), rows)
    write_jsonl(rejected_file(config.texts_dir, LEVEL_Q0), rejected)
    counts["written"] = len(rows)
    return counts


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build the Q0 text table from the interim emails.")
    ap.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    counts = build_q0(load_config(args.config))
    log.info("summary: %s", dict(counts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
