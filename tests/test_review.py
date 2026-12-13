from dataclasses import replace

import pytest
from tests.test_rewrite import FakeLlm, q0_row

from phishpipe.config import load_config
from phishpipe.review import list_mails, show_mail, summary
from phishpipe.rewrite import run_rewrite
from phishpipe.text_table import table_file, write_jsonl


@pytest.fixture
def config(tmp_path):
    cfg = replace(load_config(), texts_dir=tmp_path / "texts", trial_dir=tmp_path / "trial")
    write_jsonl(table_file(cfg.texts_dir, "Q0"), [q0_row(n) for n in range(1, 4)])
    run_rewrite(cfg, ["Q1", "Q2"], cfg.trial_dir, llm=FakeLlm({"Mail 2": "I cannot help."}))
    return cfg


def test_summary(config):
    text = summary(config, config.trial_dir)
    assert "Q1: 2 written, 1 rejected of 3 (67 % ok)" in text
    assert "refusal: 1" in text
    assert "model gemma4:e4b" in text
    assert "s per mail and level" in text


def test_list(config):
    text = list_mails(config.trial_dir)
    assert f"{1:064x}"[:12] in text
    assert "refusal" in text


def test_show_mail(config):
    text = show_mail(config, config.trial_dir, f"{1:064x}")
    assert "===== Q0 =====\nMail 1: plese login at {{URL_1}}." in text
    assert "===== Q1 =====\nMail 1: please log in at {{URL_1}}." in text
    text = show_mail(config, config.trial_dir, f"{2:064x}")
    assert "===== Q1 ===== rejected: refusal" in text


def test_show_mail_needs_unique_prefix(config):
    assert "3 mails match" in show_mail(config, config.trial_dir, "0")


def test_empty_folder(config, tmp_path):
    assert "folder:" in summary(config, tmp_path / "nothing")
