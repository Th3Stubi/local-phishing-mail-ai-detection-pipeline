"""Load the system prompt of a rewrite level. The SHA-256 of the prompt goes into the run log."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from phishpipe.config import Config


@dataclass(frozen=True)
class Prompt:
    level: str
    text: str
    sha256: str
    temperature: float


def load_prompt(config: Config, level: str) -> Prompt:
    """Raises KeyError for an unknown level and ValueError for an empty prompt file."""
    settings = config.levels[level]
    text = settings.prompt_file.read_text(encoding="utf-8").strip()
    if not text:
        raise ValueError(f"prompt file for {level} is empty: {settings.prompt_file}")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return Prompt(level, text, digest, settings.temperature)
