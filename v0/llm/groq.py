"""Groq provider (OpenAI-compatible HTTP API). Delete this file and its entry
in llm/__init__.py to remove Groq entirely."""

import os

import requests

from .base import LLMProvider, ProviderUnavailableError

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"


class GroqProvider(LLMProvider):
    name = "groq"

    def __init__(self):
        self._api_key = os.environ.get("GROQ_API_KEY")
        if not self._api_key:
            raise ProviderUnavailableError("GROQ_API_KEY not set")
        self._model = os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b")

    def generate(self, prompt: str) -> str:
        try:
            resp = requests.post(
                GROQ_URL,
                headers={"Authorization": f"Bearer {self._api_key}"},
                json={
                    "model": self._model,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0,
                },
                timeout=30,
            )
        except requests.RequestException as e:
            raise ProviderUnavailableError(f"Groq unreachable: {e}") from e

        if resp.status_code in (429, 500, 502, 503):
            raise ProviderUnavailableError(f"Groq unavailable ({resp.status_code}): {resp.text[:200]}")
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]
