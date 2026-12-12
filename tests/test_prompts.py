import hashlib
from dataclasses import replace

import pytest

from phishpipe.config import LevelConfig, load_config
from phishpipe.prompts import load_prompt


def test_config_has_q1_and_q2():
    cfg = load_config()
    assert set(cfg.levels) >= {"Q1", "Q2"}
    assert cfg.levels["Q1"].temperature == 0.2
    assert cfg.levels["Q2"].temperature == 0.6


@pytest.mark.parametrize("level", ["Q1", "Q2"])
def test_real_prompt_files_load_and_mention_placeholders(level):
    prompt = load_prompt(load_config(), level)
    assert prompt.level == level
    assert "{{URL_1}}" in prompt.text
    assert prompt.sha256 == hashlib.sha256(prompt.text.encode("utf-8")).hexdigest()


def test_prompt_hash_changes_with_text(tmp_path):
    a, b = tmp_path / "a.txt", tmp_path / "b.txt"
    a.write_text("Fix the errors.\n", encoding="utf-8")
    b.write_text("Fix the errors!\n", encoding="utf-8")
    cfg = load_config()
    cfg = replace(cfg, levels={"A": LevelConfig(a, 0.1), "B": LevelConfig(b, 0.1)})
    assert load_prompt(cfg, "A").sha256 != load_prompt(cfg, "B").sha256


def test_trailing_white_space_does_not_change_hash(tmp_path):
    a, b = tmp_path / "a.txt", tmp_path / "b.txt"
    a.write_text("Fix the errors.", encoding="utf-8")
    b.write_text("Fix the errors.\n\n", encoding="utf-8")
    cfg = replace(load_config(), levels={"A": LevelConfig(a, 0.1), "B": LevelConfig(b, 0.1)})
    assert load_prompt(cfg, "A").sha256 == load_prompt(cfg, "B").sha256


def test_empty_prompt_file_raises(tmp_path):
    empty = tmp_path / "empty.txt"
    empty.write_text("  \n", encoding="utf-8")
    cfg = replace(load_config(), levels={"Q1": LevelConfig(empty, 0.2)})
    with pytest.raises(ValueError):
        load_prompt(cfg, "Q1")


def test_unknown_level_raises():
    with pytest.raises(KeyError):
        load_prompt(load_config(), "Q9")
