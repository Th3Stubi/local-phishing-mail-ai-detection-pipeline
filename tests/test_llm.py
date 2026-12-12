from dataclasses import replace
from types import SimpleNamespace

import pytest

from phishpipe.config import load_config
from phishpipe.llm import LocalLlm, is_local_host


class FakeClient:
    """Stands in for ollama.Client, so tests never need a running model."""

    def __init__(self, content="Fixed text {{URL_1}}", done_reason="stop"):
        self.content = content
        self.done_reason = done_reason
        self.calls = []

    def chat(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(
            message=SimpleNamespace(content=self.content),
            done_reason=self.done_reason,
            prompt_eval_count=12,
            eval_count=5,
        )

    def list(self):
        return SimpleNamespace(
            models=[
                SimpleNamespace(model="other:1b", digest="aaa"),
                SimpleNamespace(model="gemma4:e4b", digest="dc35e8"),
            ]
        )


@pytest.fixture
def model():
    return replace(load_config().model, name="gemma4:e4b", host="http://localhost:11434")


def test_ask_sends_settings_and_returns_answer(model):
    client = FakeClient()
    llm = LocalLlm(model, seed=7, client=client)
    answer = llm.ask("system prompt", "user text", temperature=0.3)

    assert answer.text == "Fixed text {{URL_1}}"
    assert answer.done_reason == "stop"
    assert answer.prompt_tokens == 12
    assert answer.answer_tokens == 5
    assert answer.duration_s >= 0

    call = client.calls[0]
    assert call["model"] == "gemma4:e4b"
    assert call["messages"] == [
        {"role": "system", "content": "system prompt"},
        {"role": "user", "content": "user text"},
    ]
    assert call["think"] is model.think
    assert call["options"] == {
        "temperature": 0.3,
        "seed": 7,
        "num_ctx": model.num_ctx,
    }


def test_empty_content_becomes_empty_string(model):
    llm = LocalLlm(model, seed=1, client=FakeClient(content=None))
    assert llm.ask("s", "u", 0.2).text == ""


def test_cut_off_answer_is_reported(model):
    llm = LocalLlm(model, seed=1, client=FakeClient(done_reason="length"))
    assert llm.ask("s", "u", 0.2).done_reason == "length"


def test_digest(model):
    assert LocalLlm(model, seed=1, client=FakeClient()).digest() == "dc35e8"


def test_digest_missing_model(model):
    llm = LocalLlm(replace(model, name="missing:1b"), seed=1, client=FakeClient())
    with pytest.raises(LookupError):
        llm.digest()


@pytest.mark.parametrize(
    "host", ["http://localhost:11434", "http://127.0.0.1:11434", "http://[::1]:11434"]
)
def test_local_hosts_allowed(host):
    assert is_local_host(host)


@pytest.mark.parametrize(
    "host", ["https://api.example.com", "http://192.168.1.5:11434", "http://localhost.example.com"]
)
def test_remote_hosts_refused(model, host):
    assert not is_local_host(host)
    with pytest.raises(ValueError):
        LocalLlm(replace(model, host=host), seed=1, client=FakeClient())


def test_config_has_model_settings():
    cfg = load_config()
    assert cfg.model.name
    assert is_local_host(cfg.model.host)
    assert cfg.model.num_ctx > 0
