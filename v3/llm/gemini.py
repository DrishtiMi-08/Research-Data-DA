import os
import time

import httpx
from google import genai
from google.genai import errors as genai_errors

from .base import LLMProvider, ProviderUnavailableError


class GeminiProvider(LLMProvider):
    name = "gemini"

    def __init__(self):
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            raise ProviderUnavailableError("GEMINI_API_KEY not set")
        self._client = genai.Client(api_key=api_key)
        self._model = os.environ.get("GEMINI_MODEL", "gemini-3.6-flash")

    def generate(self, prompt: str) -> str:
        max_attempts = 4
        for attempt in range(max_attempts):
            try:
                response = self._client.models.generate_content(
                    model=self._model,
                    contents=prompt,
                    config={"response_mime_type": "application/json"},
                )
                return response.text
            except genai_errors.ServerError as e:
                if attempt == max_attempts - 1:
                    raise ProviderUnavailableError(f"Gemini overloaded: {e}") from e
                time.sleep(2**attempt)  # 1s, 2s, 4s
            except genai_errors.ClientError as e:
                if e.code == 429:
                    raise ProviderUnavailableError(f"Gemini quota exhausted: {e}") from e
                raise
            except httpx.TransportError as e:
                # Dropped connection / timeout (e.g. RemoteProtocolError): retry, then let
                # the next provider (Groq) take over instead of failing the paper.
                if attempt == max_attempts - 1:
                    raise ProviderUnavailableError(f"Gemini unreachable: {type(e).__name__}") from e
                time.sleep(2**attempt)
