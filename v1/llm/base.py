from abc import ABC, abstractmethod


class ProviderUnavailableError(Exception):
    """A provider can't serve this request right now (quota, outage, missing key).

    Raising this tells the chain to try the next provider. Any other exception
    is a real bug and is allowed to propagate.
    """


class AllProvidersUnavailableError(Exception):
    """Every configured provider raised ProviderUnavailableError."""


class LLMProvider(ABC):
    name: str

    @abstractmethod
    def generate(self, prompt: str) -> str:
        """Return the model's raw text reply to `prompt`."""
