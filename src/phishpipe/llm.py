"""Send a text to the local Ollama model and get the answer.

Only hosts on this machine are allowed. Seed and context size come from config.yaml,
the temperature is given per call (one per rewrite level).
"""

from __future__ import annotations

import argparse
import json
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from phishpipe.config import DEFAULT_CONFIG, ModelConfig, load_config
from phishpipe.prompts import load_prompt

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


@dataclass(frozen=True)
class LlmAnswer:
    text: str
    done_reason: str | None  # "stop" if finished, "length" if cut off
    duration_s: float
    prompt_tokens: int | None
    answer_tokens: int | None


def is_local_host(host: str) -> bool:
    return urlparse(host).hostname in LOCAL_HOSTS


class LocalLlm:
    def __init__(self, model: ModelConfig, seed: int, client: Any = None) -> None:
        if not is_local_host(model.host):
            raise ValueError(f"model host must be on this machine, got {model.host!r}")
        if client is None:
            import ollama  # optional dependency: pip install -e .[llm]

            client = ollama.Client(host=model.host, timeout=model.timeout_s)
        self.model = model
        self.seed = seed
        self.client = client

    def digest(self) -> str:
        """Return the full digest of the configured model (for the run log)."""
        for m in self.client.list().models:
            if m.model == self.model.name:
                return m.digest
        name = self.model.name
        raise LookupError(f"model {name!r} not found, run: ollama pull {name}")

    def server_version(self) -> str:
        """Return the Ollama server version (for the run log)."""
        url = self.model.host.rstrip("/") + "/api/version"
        with urllib.request.urlopen(url, timeout=10) as response:  # local host only, see __init__
            return str(json.load(response)["version"])

    def ask(self, system: str, user: str, temperature: float) -> LlmAnswer:
        start = time.perf_counter()
        response = self.client.chat(
            model=self.model.name,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            think=self.model.think,
            options={
                "temperature": temperature,
                "seed": self.seed,
                "num_ctx": self.model.num_ctx,
            },
        )
        return LlmAnswer(
            text=response.message.content or "",
            done_reason=response.done_reason,
            duration_s=time.perf_counter() - start,
            prompt_tokens=response.prompt_eval_count,
            answer_tokens=response.eval_count,
        )


SMOKE_TEXT = (
    "Dear costumer,\nyour acount was lockd. Plese login at {{URL_1}} to unlok it.\nThank you"
)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Send one made-up test email to the local model.")
    ap.add_argument("--level", default="Q1", help="rewrite level from config.yaml, e.g. Q1 or Q2")
    ap.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    args = ap.parse_args(argv)

    config = load_config(args.config)
    prompt = load_prompt(config, args.level)
    llm = LocalLlm(config.model, config.seed)
    print(f"model:  {config.model.name}  digest: {llm.digest()}")
    print(f"level:  {prompt.level}  temperature: {prompt.temperature}")
    print(f"prompt: {prompt.sha256[:12]}")
    answer = llm.ask(prompt.text, SMOKE_TEXT, prompt.temperature)
    print(f"time:   {answer.duration_s:.1f} s  done: {answer.done_reason}")
    print(f"tokens: prompt {answer.prompt_tokens}, answer {answer.answer_tokens}")
    print("--- input ---\n" + SMOKE_TEXT)
    print("--- answer ---\n" + answer.text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
