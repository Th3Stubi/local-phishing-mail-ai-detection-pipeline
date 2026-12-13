"""Look at rewrite results: a summary, a list of mails, or Q0/Q1/Q2 of one mail side by side.

Only prints to the terminal, never writes files.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from phishpipe.config import DEFAULT_CONFIG, Config, load_config
from phishpipe.rewrite import RUNS_FILE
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


def summary(config: Config, out_dir: Path) -> str:
    lines = [f"folder: {out_dir}"]
    total_q0 = sum(1 for _ in read_text_rows(table_file(config.texts_dir, LEVEL_Q0)))
    for level in LEVELS:
        written = _jsonl(table_file(out_dir, level))
        reasons = Counter(r["reason"] for r in _jsonl(rejected_file(out_dir, level)))
        if not written and not reasons:
            continue
        done = len(written) + sum(reasons.values())
        lines.append(f"{level}: {len(written)} written, {sum(reasons.values())} rejected "
                     f"of {done} ({100 * len(written) / done:.0f} % ok)")
        for reason, n in reasons.most_common():
            lines.append(f"    {reason}: {n}")
    runs = _jsonl(out_dir / RUNS_FILE)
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
