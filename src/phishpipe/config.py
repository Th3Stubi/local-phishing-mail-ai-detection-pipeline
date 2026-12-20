"""Load settings from config.yaml."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import yaml

DEFAULT_CONFIG = Path(__file__).resolve().parents[2] / "config.yaml"


@dataclass(frozen=True)
class ModelConfig:
    name: str
    host: str
    num_ctx: int
    max_input_chars: int
    think: bool
    timeout_s: float


@dataclass(frozen=True)
class LevelConfig:
    prompt_file: Path
    temperature: float


@dataclass(frozen=True)
class Q0Filter:
    min_words: int
    min_english_confidence: float


@dataclass(frozen=True)
class Config:
    model: ModelConfig
    seed: int
    levels: dict[str, LevelConfig]  # "Q1", "Q2", ...
    raw_dir: Path
    interim_dir: Path
    processed_dir: Path
    metadata_file: Path
    texts_dir: Path  # text table, one JSONL file per level
    trial_dir: Path  # test runs of the rewrite
    date_cutoff: datetime  # timezone-aware, UTC
    q0_filter: Q0Filter


def load_config(path: Path | str = DEFAULT_CONFIG) -> Config:
    path = Path(path).resolve()
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    base = path.parent
    paths = data["paths"]
    m = data["model"]
    qf = data["q0_filter"]
    cutoff = datetime.strptime(str(data["date_cutoff"]), "%Y-%m-%d").replace(tzinfo=UTC)
    return Config(
        model=ModelConfig(
            name=str(m["name"]),
            host=str(m["host"]),
            num_ctx=int(m["num_ctx"]),
            max_input_chars=int(m["max_input_chars"]),
            think=bool(m["think"]),
            timeout_s=float(m["timeout_s"]),
        ),
        seed=int(data["seed"]),
        levels={
            str(name): LevelConfig(
                prompt_file=base / level["prompt"],
                temperature=float(level["temperature"]),
            )
            for name, level in data["levels"].items()
        },
        raw_dir=base / paths["raw"],
        interim_dir=base / paths["interim"],
        processed_dir=base / paths["processed"],
        metadata_file=base / paths["metadata"],
        texts_dir=base / paths["texts"],
        trial_dir=base / paths["trial"],
        date_cutoff=cutoff,
        q0_filter=Q0Filter(
            min_words=int(qf["min_words"]),
            min_english_confidence=float(qf["min_english_confidence"]),
        ),
    )
