"""Provider-agnostic LLM access.

Callers use `generate_with_fallback(prompt)` and never import a vendor SDK.

Configuration (env):
    LLM_PROVIDERS=gemini,groq   ordered fallback chain (default: gemini,groq)

To remove a provider: drop it from LLM_PROVIDERS (or delete its file, its
import, and its line in REGISTRY). To add or swap one (e.g. a paid/scalable vendor): add a
module implementing LLMProvider and register it below.
"""

import os

from dotenv import load_dotenv

from ratelimit import try_acquire

from .base import AllProvidersUnavailableError, LLMProvider, ProviderUnavailableError
from .gemini import GeminiProvider
from .groq import GroqProvider

load_dotenv()

REGISTRY: dict[str, type[LLMProvider]] = {
    "gemini": GeminiProvider,
    "groq": GroqProvider,
}


def build_chain() -> list[LLMProvider]:
    names = [n.strip() for n in os.environ.get("LLM_PROVIDERS", "gemini,groq").split(",") if n.strip()]
    chain = []
    for name in names:
        if name not in REGISTRY:
            raise ValueError(f"Unknown LLM provider {name!r}; known: {sorted(REGISTRY)}")
        try:
            chain.append(REGISTRY[name]())
        except ProviderUnavailableError as e:
            print(f"[llm] skipping {name}: {e}")
    return chain


def generate_with_fallback(prompt: str) -> str:
    chain = build_chain()
    for provider in chain:
        if not try_acquire(provider.name):
            print(f"[llm] {provider.name} at its per-minute budget, trying next")
            continue
        try:
            return provider.generate(prompt)
        except ProviderUnavailableError as e:
            print(f"[llm] {provider.name} unavailable, trying next: {e}")
    raise AllProvidersUnavailableError("No LLM provider could serve the request.")


__all__ = ["generate_with_fallback", "AllProvidersUnavailableError", "ProviderUnavailableError"]
