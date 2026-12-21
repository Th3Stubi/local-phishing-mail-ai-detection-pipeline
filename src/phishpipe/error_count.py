"""Count language errors in Q0, Q1 and Q2 with LanguageTool (local server, official 6.6).

Only mails that have all three levels are counted. Each placeholder becomes its own
neutral URL first. Spelling hits on names, acronyms and codes (ALL CAPS, CamelCase,
digits, addresses) are not counted, because they stay the same in every level; the
raw total is kept as `errors_all`. Results are given in total and per year (Date header
year from the metadata table). The output has numbers only.
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import re
import statistics
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from phishpipe.config import DEFAULT_CONFIG, load_config
from phishpipe.language import words
from phishpipe.text_table import read_text_rows, table_file
from phishpipe.urls import PLACEHOLDER_RE

log = logging.getLogger(__name__)

LEVELS = ("Q0", "Q1", "Q2")
LT_VERSION = "6.6"  # official release from languagetool.org, not the wrapper's own build
LANGUAGE = "en-US"
NEUTRAL_URL = "https://example.com/{}"
SPELLING_RULE_PREFIX = "MORFOLOGIK_RULE"
COUNTS_FILE = "error_counts.csv"
SUMMARY_FILE = "error_summary.json"

# Takes a text, returns (category, rule id, marked text) per hit, for example ("TYPOS", ...).
Checker = Callable[[str], list[tuple[str, str, str]]]
IGNORED = "IGNORED_NAME_OR_CODE"
UNKNOWN = "unknown"  # mail not in the metadata table
_NAME_OR_CODE = re.compile(r"\d|[@./_\\:]|[a-z][A-Z]")


@dataclass
class MailCount:
    hash: str
    level: str
    words: int
    categories: Counter = field(default_factory=Counter)
    ignored: int = 0
    source: str = UNKNOWN
    year: str = UNKNOWN

    @property
    def errors(self) -> int:
        return sum(self.categories.values())


def prepare(text: str) -> str:
    return PLACEHOLDER_RE.sub(lambda m: NEUTRAL_URL.format(m.group(1)), text)


def is_name_or_code(rule_id: str, marked: str) -> bool:
    """A spelling hit on ALL CAPS, CamelCase, digits or an address: a name, acronym or code."""
    if not rule_id.startswith(SPELLING_RULE_PREFIX):
        return False
    return (marked.isupper() and len(marked) > 1) or bool(_NAME_OR_CODE.search(marked))


def read_origin(metadata_file: Path | None) -> dict[str, tuple[str, str]]:
    """hash -> (source, year) from the metadata table; empty if there is no table."""
    if metadata_file is None or not metadata_file.exists():
        return {}
    with metadata_file.open(newline="", encoding="utf-8") as f:
        return {r["hash"]: (r["source"], r["year"]) for r in csv.DictReader(f)}


def load_levels(texts_dir: Path) -> dict[str, dict[str, str]]:
    """Texts of the mails that have all three levels: level -> hash -> text."""
    levels = {
        level: {r.hash: r.text for r in read_text_rows(table_file(texts_dir, level))}
        for level in LEVELS
    }
    common = set.intersection(*(set(t) for t in levels.values()))
    return {
        level: {h: t for h, t in texts.items() if h in common}
        for level, texts in levels.items()
    }


def count_errors(levels: dict[str, dict[str, str]], check: Checker) -> list[MailCount]:
    counts = []
    for level, texts in levels.items():
        for digest in sorted(texts):
            text = texts[digest]
            hits = check(prepare(text))
            kept = Counter(cat for cat, rule, marked in hits if not is_name_or_code(rule, marked))
            counts.append(
                MailCount(digest, level, len(words(text)), kept, len(hits) - sum(kept.values()))
            )
        log.info("%s: %d mails checked", level, len(texts))
    return counts


def summarize(counts: list[MailCount]) -> dict:
    """Per level: mails, words, errors, errors per 100 words (all words together and
    median per mail), and errors per 100 words for each category."""
    summary = {}
    for level in LEVELS:
        rows = [c for c in counts if c.level == level]
        n_words = sum(c.words for c in rows)
        n_errors = sum(c.errors for c in rows)
        categories: Counter = sum((c.categories for c in rows), Counter())
        per_mail = [100 * c.errors / c.words for c in rows if c.words]
        summary[level] = {
            "mails": len(rows),
            "words": n_words,
            "errors": n_errors,
            "errors_all": n_errors + sum(c.ignored for c in rows),
            "per_100_words": round(100 * n_errors / n_words, 2) if n_words else 0.0,
            "median_per_100_words": round(statistics.median(per_mail), 2) if per_mail else 0.0,
            "mails_without_errors": sum(c.errors == 0 for c in rows),
            "categories_per_100_words": {
                name: round(100 * value / n_words, 2) if n_words else 0.0
                for name, value in categories.most_common()
            },
        }
    return summary


def summarize_by_year(counts: list[MailCount]) -> dict:
    """The same summary for each year on its own."""
    years = sorted({c.year for c in counts})
    return {year: summarize([c for c in counts if c.year == year]) for year in years}


def write_counts(path: Path, counts: list[MailCount]) -> None:
    names = sorted({name for c in counts for name in c.categories})
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        head = ["hash", "source", "year", "level", "words", "errors", IGNORED.lower()]
        writer.writerow([*head, *names])
        for c in counts:
            cells = [c.categories[n] for n in names]
            row = [c.hash, c.source, c.year, c.level, c.words, c.errors, c.ignored]
            writer.writerow([*row, *cells])


@contextmanager
def language_tool() -> Iterator[Checker]:
    """Start the local LanguageTool server (downloaded once on first use) and stop it after."""
    try:
        import language_tool_python
    except ImportError as e:
        raise ImportError("error counting needs LanguageTool: pip install -e .[quality]") from e
    # No remote_server: the text never leaves the computer.
    tool = language_tool_python.LanguageTool(LANGUAGE, language_tool_download_version=LT_VERSION)
    try:
        def check(text: str) -> list[tuple[str, str, str]]:
            return [
                (m.category, m.rule_id, text[m.offset : m.offset + m.error_length])
                for m in tool.check(text)
            ]

        yield check
    finally:
        tool.close()


def wrapper_version() -> str | None:
    try:
        from importlib.metadata import version

        return version("language_tool_python")
    except Exception:  # noqa: BLE001 - only for the log
        return None


def run(texts_dir: Path, check: Checker | None = None, metadata_file: Path | None = None) -> dict:
    levels = load_levels(texts_dir)
    if check is None:
        with language_tool() as lt_check:
            counts = count_errors(levels, lt_check)
    else:
        counts = count_errors(levels, check)
    origin = read_origin(metadata_file)
    for c in counts:
        c.source, c.year = origin.get(c.hash, (UNKNOWN, UNKNOWN))
    summary = {
        "created": datetime.now(UTC).isoformat(timespec="seconds"),
        "languagetool_version": LT_VERSION,
        "language_tool_python_version": wrapper_version(),
        "language": LANGUAGE,
        "levels": summarize(counts),
        "by_year": summarize_by_year(counts),
    }
    write_counts(texts_dir / COUNTS_FILE, counts)
    (texts_dir / SUMMARY_FILE).write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def print_summary(summary: dict) -> None:
    print(f"LanguageTool {summary['languagetool_version']}, {summary['language']}")
    head = f"{'level':6} {'mails':>6} {'words':>8} {'errors':>7} {'all':>6}"
    print(head + f" {'per 100':>8} {'median':>7}")
    for level, s in summary["levels"].items():
        print(f"{level:6} {s['mails']:>6} {s['words']:>8} {s['errors']:>7} {s['errors_all']:>6} "
              f"{s['per_100_words']:>8} {s['median_per_100_words']:>7}")
    print("errors = without spelling hits on names, acronyms and codes; all = raw count")
    print("errors per 100 words by category:")
    names = sorted({n for s in summary["levels"].values() for n in s["categories_per_100_words"]})
    print(f"  {'category':22}" + "".join(f"{level:>8}" for level in LEVELS))
    for name in names:
        per_level = [summary["levels"][lv]["categories_per_100_words"] for lv in LEVELS]
        cells = "".join(f"{c.get(name, 0.0):>8}" for c in per_level)
        print(f"  {name:22}{cells}")
    print("errors per 100 words by year:")
    print(f"  {'year':8} {'mails':>6}" + "".join(f"{level:>8}" for level in LEVELS))
    for year, levels in summary["by_year"].items():
        cells = "".join(f"{levels[lv]['per_100_words']:>8}" for lv in LEVELS)
        print(f"  {year:8} {levels['Q0']['mails']:>6}{cells}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Count language errors in Q0, Q1 and Q2.")
    ap.add_argument("--dir", type=Path, help="folder with q0/q1/q2.jsonl (default: texts folder)")
    ap.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    config = load_config(args.config)
    texts_dir = args.dir or config.texts_dir
    print_summary(run(texts_dir, metadata_file=config.metadata_file))
    print(f"written: {texts_dir / COUNTS_FILE}, {texts_dir / SUMMARY_FILE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
