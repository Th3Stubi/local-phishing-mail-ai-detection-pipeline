"""Look at rewrite results: a summary (total and per year), a list of mails, or Q0/Q1/Q2
of one mail side by side. The year is the Date header year from the metadata table.

Only prints to the terminal, never writes files.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from phishpipe.config import DEFAULT_CONFIG, Config, load_config
from phishpipe.error_count import UNKNOWN, read_origin
from phishpipe.rewrite import read_runs
from phishpipe.text_table import LEVEL_Q0, read_text_rows, rejected_file, table_file

LEVELS = ["Q1", "Q2"]


def _jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _status(out_dir: Path) -> dict[str, dict[str, str]]:
    """hash -> level -> "ok" or the reject reason."""
    status: dict[str, dict[str, str]] = {}
    for level in LEVELS:
        for row in _jsonl(table_file(out_dir, level)):
            status.setdefault(row["hash"], {})[level] = "ok"
        for row in _jsonl(rejected_file(out_dir, level)):
            status.setdefault(row["hash"], {})[level] = row["reason"]
    return status


def _year_lines(level_rows: list[dict], level_rejects: list[dict], q0_years: Counter,
                year_of: dict[str, str]) -> list[str]:
    """One line per year: ok, rejected, open (Q0 mails not done yet) and the reject reasons."""
    ok = Counter(year_of.get(r["hash"], UNKNOWN) for r in level_rows)
    reasons: dict[str, Counter] = {}
    for r in level_rejects:
        reasons.setdefault(year_of.get(r["hash"], UNKNOWN), Counter())[r["reason"]] += 1
    lines = []
    for year in sorted(set(q0_years) | set(ok) | set(reasons)):
        rejected = sum(reasons.get(year, Counter()).values())
        done = ok[year] + rejected
        share = f"{100 * ok[year] / done:.0f} % ok" if done else "-"
        open_ = max(q0_years[year] - done, 0)
        why = ", ".join(f"{k} {n}" for k, n in reasons.get(year, Counter()).most_common())
        lines.append(f"    {year}: {ok[year]} ok, {rejected} rejected, {open_} open "
                     f"of {q0_years[year]} Q0 ({share})" + (f"  [{why}]" if why else ""))
    return lines


def summary(config: Config, out_dir: Path) -> str:
    lines = [f"folder: {out_dir}"]
    q0 = list(read_text_rows(table_file(config.texts_dir, LEVEL_Q0)))
    total_q0 = len(q0)
    year_of = {h: year for h, (_, year) in read_origin(config.metadata_file).items()}
    q0_years = Counter(year_of.get(r.hash, UNKNOWN) for r in q0)
    for level in LEVELS:
        written = _jsonl(table_file(out_dir, level))
        rejects = _jsonl(rejected_file(out_dir, level))
        reasons = Counter(r["reason"] for r in rejects)
        if not written and not reasons:
            continue
        done = len(written) + sum(reasons.values())
        lines.append(f"{level}: {len(written)} written, {sum(reasons.values())} rejected "
                     f"of {done} ({100 * len(written) / done:.0f} % ok)")
        for reason, n in reasons.most_common():
            lines.append(f"    {reason}: {n}")
        lines.append("  per year (Date header):")
        lines.extend(_year_lines(written, rejects, q0_years, year_of))
    runs = read_runs(out_dir)
    calls = sum(sum(c.values()) - c.get("skipped_done", 0)
                for r in runs for c in r["counts"].values())
    llm_seconds = sum(sum(r.get("llm_seconds", {}).values()) for r in runs)
    if runs:
        last = runs[-1]
        lines.append(f"runs: {len(runs)}, last {last['run_id']} ({last['status']}), "
                     f"model {last['model']}, ollama {last['ollama_version']}")
    if calls:
        per_mail = llm_seconds / calls
        lines.append(f"time: {per_mail:.1f} s per mail and level (first call includes model "
                     f"load); for all {total_q0} Q0 mails about "
                     f"{per_mail * total_q0 * len(LEVELS) / 60:.0f} min for Q1+Q2")
    return "\n".join(lines)


def list_mails(out_dir: Path) -> str:
    rows = sorted(_status(out_dir).items())
    lines = [f"{'hash':12}  " + "  ".join(f"{level:20}" for level in LEVELS)]
    for digest, levels in rows:
        lines.append(f"{digest[:12]}  " + "  ".join(f"{levels.get(lv, '-'):20}" for lv in LEVELS))
    return "\n".join(lines)


def show_mail(config: Config, out_dir: Path, prefix: str) -> str:
    q0 = [r for r in read_text_rows(table_file(config.texts_dir, LEVEL_Q0))
          if r.hash.startswith(prefix)]
    if len(q0) != 1:
        return f"{len(q0)} mails match {prefix!r}, give a longer hash prefix"
    row = q0[0]
    parts = [f"hash {row.hash}  source {row.text_source}  urls {len(row.urls)}",
             f"===== Q0 =====\n{row.text}"]
    for level in LEVELS:
        found = [r for r in _jsonl(table_file(out_dir, level)) if r["hash"] == row.hash]
        rejected = [r for r in _jsonl(rejected_file(out_dir, level)) if r["hash"] == row.hash]
        if found:
            parts.append(f"===== {level} =====\n{found[-1]['text']}")
        elif rejected:
            r = rejected[-1]
            parts.append(f"===== {level} ===== rejected: {r['reason']} {r['detail']}")
        else:
            parts.append(f"===== {level} ===== not done")
    return "\n".join(parts)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Look at rewrite results.")
    ap.add_argument("hash", nargs="?", help="hash prefix of one mail: show Q0/Q1/Q2")
    ap.add_argument("--list", action="store_true", help="list all mails with their status")
    ap.add_argument("--dir", type=Path, help="results folder (default: trial folder)")
    ap.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    args = ap.parse_args(argv)

    config = load_config(args.config)
    out_dir = args.dir or config.trial_dir
    if args.hash:
        print(show_mail(config, out_dir, args.hash))
    elif args.list:
        print(list_mails(out_dir))
    else:
        print(summary(config, out_dir))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
