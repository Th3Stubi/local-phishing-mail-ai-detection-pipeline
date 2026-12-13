"""Rewrite Q0 texts into Q1/Q2 with the local model and check every answer.

Rows are appended one by one. A new run skips mails that already have a row or a
reject for that level, so a stopped run continues where it ended. Each run writes a
record to runs.jsonl at the start (status "running") and again at the end; the last
record of a run_id counts. A run that was killed stays "running". Lines that are only a
placeholder at the start and end are held back from the model (see edge_lines).
"""

from __future__ import annotations

import argparse
import json
import logging
import random
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from phishpipe.answer_check import check_answer, check_input
from phishpipe.config import DEFAULT_CONFIG, Config, load_config
from phishpipe.edge_lines import join_edges, split_edges
from phishpipe.llm import LocalLlm
from phishpipe.prompts import Prompt, load_prompt
from phishpipe.text_table import (
    LEVEL_Q0,
    Rejected,
    TextRow,
    append_jsonl,
    read_hashes,
    read_text_rows,
    rejected_file,
    table_file,
)

log = logging.getLogger(__name__)

RUNS_FILE = "runs.jsonl"


def select_rows(rows: list[TextRow], limit: int | None, seed: int) -> list[TextRow]:
    """Shuffle with the seed and take the first `limit` rows, so a small sample is part
    of every larger one. Without a limit all rows are used, in file order."""
    if limit is None:
        return list(rows)
    order = list(range(len(rows)))
    random.Random(seed).shuffle(order)
    return [rows[i] for i in sorted(order[:limit])]


def _new_run_id() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")


def read_runs(out_dir: Path) -> list[dict]:
    """The last record of every run, in start order."""
    path = out_dir / RUNS_FILE
    if not path.exists():
        return []
    runs: dict[str, dict] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            record = json.loads(line)
            runs[record["run_id"]] = record
    return list(runs.values())


def run_rewrite(
    config: Config,
    levels: list[str],
    out_dir: Path,
    limit: int | None = None,
    llm: Any = None,
) -> dict:
    """Run the rewrite and return the run record (also appended to runs.jsonl)."""
    llm = llm or LocalLlm(config.model, config.seed)
    prompts = {level: load_prompt(config, level) for level in levels}
    q0 = list(read_text_rows(table_file(config.texts_dir, LEVEL_Q0)))
    rows = select_rows(q0, limit, config.seed)

    run_id = _new_run_id()
    record: dict = {
        "run_id": run_id,
        "started": datetime.now(UTC).isoformat(timespec="seconds"),
        "status": "running",
        "model": config.model.name,
        "model_digest": llm.digest(),
        "ollama_version": llm.server_version(),
        "seed": config.seed,
        "num_ctx": config.model.num_ctx,
        "think": config.model.think,
        "max_input_chars": config.model.max_input_chars,
        "levels": {
            p.level: {"prompt_sha256": p.sha256, "temperature": p.temperature}
            for p in prompts.values()
        },
        "limit": limit,
        "selected": len(rows),
        "counts": {},
        "llm_seconds": {},
    }
    append_jsonl(out_dir / RUNS_FILE, record)  # so even a killed run has its settings logged
    log.info("run %s: %d mails, levels %s, out %s", run_id, len(rows), levels, out_dir)
    start = time.perf_counter()

    try:
        for level, prompt in prompts.items():
            counts: Counter = Counter()
            record["counts"][level] = counts
            _rewrite_level(config, llm, prompt, rows, out_dir, run_id, counts, record)
        record["status"] = "done"
    except BaseException:  # also Ctrl+C: keep the record, finished rows are already saved
        record["status"] = "aborted"
        raise
    finally:
        record["counts"] = {k: dict(v) for k, v in record["counts"].items()}
        record["seconds"] = round(time.perf_counter() - start, 1)
        append_jsonl(out_dir / RUNS_FILE, record)
        log.info("run %s %s after %.1f s: %s", run_id, record["status"], record["seconds"],
                 record["counts"])
    return record


def _rewrite_level(
    config: Config,
    llm: Any,
    prompt: Prompt,
    rows: list[TextRow],
    out_dir: Path,
    run_id: str,
    counts: Counter,
    record: dict,
) -> None:
    level = prompt.level
    out_file, rej_file = table_file(out_dir, level), rejected_file(out_dir, level)
    done = read_hashes(out_file) | read_hashes(rej_file)
    seconds = 0.0

    for row in rows:
        if row.hash in done:
            counts["skipped_done"] += 1
            continue
        head, body, tail = split_edges(row.text)
        checked = check_input(prompt.text, body, config.model.max_input_chars)
        if not checked.ok:
            _reject(rej_file, row, level, checked.reason, checked.detail, run_id, counts)
            continue

        answer = llm.ask(prompt.text, body, prompt.temperature)
        seconds += answer.duration_s
        record["llm_seconds"][level] = round(seconds, 1)
        result = check_answer(
            answer,
            original=body,
            urls=row.urls,
            input_chars=len(prompt.text) + len(body),
            num_ctx=config.model.num_ctx,
            head=head,
            tail=tail,
        )
        if not result.ok:
            _reject(rej_file, row, level, result.reason, result.detail, run_id, counts)
            continue

        text = join_edges(head, answer.text.replace("\r\n", "\n").strip(), tail)
        append_jsonl(out_file, TextRow(row.hash, level, row.text_source, text, row.urls, run_id))
        counts["written"] += 1
        log.info("%s %s: written (%.1f s)", level, row.hash[:12], answer.duration_s)


def _reject(
    path: Path, row: TextRow, level: str, reason: str, detail: str, run_id: str, counts: Counter
) -> None:
    append_jsonl(path, Rejected(row.hash, level, reason, detail, run_id))
    counts[reason] += 1
    log.warning("%s %s: %s %s", level, row.hash[:12], reason, detail)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Rewrite Q0 texts with the local model.")
    ap.add_argument("--levels", default="Q1,Q2", help="comma list, for example Q1 or Q1,Q2")
    ap.add_argument("--limit", type=int, default=None, help="number of mails (seeded sample)")
    target = ap.add_mutually_exclusive_group()
    target.add_argument("--out", type=Path, help="output folder (default: trial folder)")
    target.add_argument("--final", action="store_true", help="write to the real texts folder")
    ap.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # no line per HTTP request
    config = load_config(args.config)
    out_dir = config.texts_dir if args.final else (args.out or config.trial_dir)
    levels = [level.strip() for level in args.levels.split(",") if level.strip()]
    try:
        run_rewrite(config, levels, out_dir, args.limit)
    except KeyboardInterrupt:
        log.warning("stopped with Ctrl+C. Finished rows are saved; run the same command to go on.")
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
