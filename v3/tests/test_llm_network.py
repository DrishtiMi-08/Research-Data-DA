"""A dropped connection to Gemini must not fail the paper: retry, then fall back."""

import httpx
import pytest

import llm
from llm import gemini
from llm.base import ProviderUnavailableError


class FlakyModels:
    def __init__(self, failures):
        self.failures, self.calls = failures, 0

    def generate_content(self, **kwargs):
        self.calls += 1
        if self.calls <= self.failures:
            raise httpx.RemoteProtocolError("Server disconnected without sending a response.")
        return type("R", (), {"text": '{"datasets": []}'})()


def provider(monkeypatch, failures):
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.setattr(gemini.time, "sleep", lambda s: None)
    p = gemini.GeminiProvider()
    p._client = type("C", (), {"models": FlakyModels(failures)})()
    return p


def test_gemini_retries_a_dropped_connection(monkeypatch):
    p = provider(monkeypatch, failures=2)
    assert p.generate("prompt") == '{"datasets": []}'
    assert p._client.models.calls == 3


def test_gemini_gives_way_to_the_next_provider_when_the_network_stays_down(monkeypatch):
    p = provider(monkeypatch, failures=10)
    with pytest.raises(ProviderUnavailableError, match="unreachable"):
        p.generate("prompt")

    class Groq:
        name = "groq"

        def generate(self, prompt):
            return "from groq"

    monkeypatch.setattr(llm, "build_chain", lambda: [provider(monkeypatch, failures=10), Groq()])
    monkeypatch.setattr(llm, "try_acquire", lambda name: True)
    assert llm.generate_with_fallback("prompt") == "from groq"
