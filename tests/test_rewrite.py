import json
from dataclasses import replace

import pytest

from phishpipe import rewrite
from phishpipe.config import load_config
from phishpipe.llm import LlmAnswer
from phishpipe.rewrite import RUNS_FILE, read_runs, run_rewrite, select_rows
from phishpipe.text_table import (
    TextRow,
    read_text_rows,
    rejected_file,
    table_file,
    write_jsonl,
)


def q0_row(n: int, text: str | None = None) -> TextRow:
    return TextRow(
        hash=f"{n:064x}",
        level="Q0",
        text_source="html",
        text=text or f"Mail {n}: plese login at {{{{URL_1}}}}.",
        urls=[f"http://example.com/{n}"],
    )


class FakeLlm:
    """Stands in for LocalLlm. `answers` maps a word in the input to a reply."""

    def __init__(self, answers: dict[str, str] | None = None, crash_after: int | None = None):
        self.answers = answers or {}
        self.crash_after = crash_after
        self.calls: list[tuple[str, float]] = []

    def digest(self) -> str:
        return "fakedigest"

    def server_version(self) -> str:
        return "0.0.0-test"

    def ask(self, system: str, user: str, temperature: float) -> LlmAnswer:
        if self.crash_after is not None and len(self.calls) >= self.crash_after:
            raise ConnectionError("model stopped")
        self.calls.append((user, temperature))
        reply = next((r for key, r in self.answers.items() if key in user), None)
        if reply is None:
            reply = user.replace("plese login", "please log in")
        tokens = len(system + user) // 4
        return LlmAnswer(reply, "stop", 0.5, prompt_tokens=tokens, answer_tokens=10)


@pytest.fixture
def config(tmp_path):
    cfg = replace(load_config(), texts_dir=tmp_path / "texts", trial_dir=tmp_path / "trial")
    write_jsonl(table_file(cfg.texts_dir, "Q0"), [q0_row(n) for n in range(1, 6)])
    return cfg


def rows(path):
    return list(read_text_rows(path)) if path.exists() else []


def jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_good_answers_are_written_with_run_id(config):
    out = config.trial_dir
    record = run_rewrite(config, ["Q1"], out, llm=FakeLlm())

    written = rows(table_file(out, "Q1"))
    assert len(written) == 5
    assert all(r.level == "Q1" and r.run_id == record["run_id"] for r in written)
    assert written[0].text == "Mail 1: please log in at {{URL_1}}."
    assert written[0].urls == ["http://example.com/1"]  # same URLs as Q0
    assert written[0].text_source == "html"
    assert record["status"] == "done"
    assert record["counts"] == {"Q1": {"written": 5}}


def test_bad_answers_are_rejected_and_never_replaced_by_the_original(config):
    llm = FakeLlm(
        {
            "Mail 2": "I'm sorry, but I can't help with phishing.",
            "Mail 3": "Here is the corrected email:\nMail 3: please log in at {{URL_1}}.",
            "Mail 4": "Mail 4: please log in now.",
        }
    )
    out = config.trial_dir
    run_rewrite(config, ["Q1"], out, llm=llm)

    assert [r.hash[-1] for r in rows(table_file(out, "Q1"))] == ["1", "5"]
    rejected = jsonl(rejected_file(out, "Q1"))
    assert [(r["hash"][-1], r["reason"]) for r in rejected] == [
        ("2", "refusal"),
        ("3", "preamble"),
        ("4", "missing_placeholder"),
    ]
    q0_texts = {r.text for r in rows(table_file(config.texts_dir, "Q0"))}
    assert not q0_texts & {r.text for r in rows(table_file(out, "Q1"))}


def test_too_long_input_is_not_sent(config):
    cfg = replace(config, model=replace(config.model, max_input_chars=10))
    llm = FakeLlm()
    run_rewrite(cfg, ["Q1"], cfg.trial_dir, llm=llm)
    assert llm.calls == []
    assert {r["reason"] for r in jsonl(rejected_file(cfg.trial_dir, "Q1"))} == {"input_too_long"}


def with_temperatures(config, q1: float, q2: float):
    levels = {"Q1": replace(config.levels["Q1"], temperature=q1),
              "Q2": replace(config.levels["Q2"], temperature=q2)}
    return replace(config, levels=levels)


def test_each_level_uses_its_temperature(config):
    config = with_temperatures(config, 0.1, 0.7)
    llm = FakeLlm()
    run_rewrite(config, ["Q1", "Q2"], config.trial_dir, limit=1, llm=llm)
    assert [t for _, t in llm.calls] == [0.1, 0.7]
    assert len(rows(table_file(config.trial_dir, "Q2"))) == 1


def test_stopped_run_continues_without_duplicates(config):
    out = config.trial_dir
    with pytest.raises(ConnectionError):
        run_rewrite(config, ["Q1"], out, llm=FakeLlm(crash_after=2))
    assert len(rows(table_file(out, "Q1"))) == 2

    llm = FakeLlm()
    record = run_rewrite(config, ["Q1"], out, llm=llm)
    hashes = [r.hash for r in rows(table_file(out, "Q1"))]
    assert len(hashes) == len(set(hashes)) == 5
    assert len(llm.calls) == 3
    assert record["counts"]["Q1"] == {"skipped_done": 2, "written": 3}

    assert [r["status"] for r in read_runs(out)] == ["aborted", "done"]
    all_records = [r["status"] for r in jsonl(out / RUNS_FILE)]
    assert all_records == ["running", "aborted", "running", "done"]


def test_killed_run_keeps_its_settings(config):
    """A hard kill skips `finally`; the start record must already be there."""

    class Killed(BaseException):
        pass

    class KilledLlm(FakeLlm):
        def ask(self, system, user, temperature):
            if self.calls:
                raise Killed
            return super().ask(system, user, temperature)

    out = config.trial_dir
    with pytest.raises(Killed):
        run_rewrite(config, ["Q1"], out, llm=KilledLlm())
    first_line = json.loads((out / RUNS_FILE).read_text(encoding="utf-8").splitlines()[0])
    assert first_line["status"] == "running"
    assert first_line["model_digest"] == "fakedigest"
    row = next(read_text_rows(table_file(out, "Q1")))
    assert row.run_id == first_line["run_id"]


def test_rejected_mails_are_skipped_in_the_next_run(config):
    out = config.trial_dir
    run_rewrite(config, ["Q1"], out, llm=FakeLlm({"Mail 2": "I cannot help with this."}))
    llm = FakeLlm()
    run_rewrite(config, ["Q1"], out, llm=llm)
    assert llm.calls == []


def test_run_record_has_settings(config):
    config = with_temperatures(config, 0.1, 0.7)
    record = run_rewrite(config, ["Q1", "Q2"], config.trial_dir, limit=2, llm=FakeLlm())
    saved = read_runs(config.trial_dir)[-1]
    assert saved == json.loads(json.dumps(record))
    assert saved["model"] == config.model.name
    assert saved["model_digest"] == "fakedigest"
    assert saved["ollama_version"] == "0.0.0-test"
    assert saved["seed"] == config.seed
    assert saved["selected"] == 2
    assert set(saved["levels"]) == {"Q1", "Q2"}
    assert len(saved["levels"]["Q1"]["prompt_sha256"]) == 64
    assert saved["levels"]["Q2"]["temperature"] == 0.7


def test_q0_folder_is_not_written(config):
    before = sorted(p.name for p in config.texts_dir.iterdir())
    run_rewrite(config, ["Q1"], config.trial_dir, llm=FakeLlm())
    assert sorted(p.name for p in config.texts_dir.iterdir()) == before


def test_sample_is_fixed_and_nested():
    all_rows = [q0_row(n) for n in range(1, 101)]
    small = select_rows(all_rows, 3, seed=42)
    big = select_rows(all_rows, 20, seed=42)
    assert small == select_rows(all_rows, 3, seed=42)
    assert len(big) == 20
    assert set(r.hash for r in small) <= set(r.hash for r in big)
    assert select_rows(all_rows, 3, seed=7) != small
    assert select_rows(all_rows, None, seed=42) == all_rows


def test_ctrl_c_gives_short_message_and_exit_code(monkeypatch, caplog):
    def stop(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(rewrite, "run_rewrite", stop)
    assert rewrite.main(["--levels", "Q1", "--limit", "1"]) == 130
    assert "Ctrl+C" in caplog.text


def test_edge_placeholder_lines_are_not_sent_and_put_back(config):
    text = "{{URL_1}}\n\nMail 9: plese login at {{URL_2}}."
    row = replace(q0_row(9, text), urls=["http://example.com/logo", "http://example.com/9"])
    write_jsonl(table_file(config.texts_dir, "Q0"), [row])
    llm = FakeLlm()
    run_rewrite(config, ["Q2"], config.trial_dir, llm=llm)

    assert llm.calls[0][0] == "Mail 9: plese login at {{URL_2}}."
    [written] = rows(table_file(config.trial_dir, "Q2"))
    assert written.text == "{{URL_1}}\n\nMail 9: please log in at {{URL_2}}."
