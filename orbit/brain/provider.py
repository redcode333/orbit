"""What the brain needs from whoever runs the models."""

from typing import Any, Protocol

from orbit.brain.catalog import Catalog
from orbit.models import Frozen


class Image(Frozen):
    mime_type: str
    data: bytes


class Source(Frozen):
    url: str
    title: str = ""


class Ask(Frozen):
    model: str
    system: str
    prompt: str
    thinking: str
    images: tuple[Image, ...] = ()
    # A JSON schema the answer has to follow.
    schema_: dict[str, Any] | None = None
    search: bool = False


class Raw(Frozen):
    text: str
    sources: tuple[Source, ...] = ()
    input_tokens: int = 0
    output_tokens: int = 0


class ProviderError(Exception):
    pass


class TooBusy(ProviderError):
    """Too many requests, or the service is overloaded. `wait` is what it asked for."""

    def __init__(
        self, wait: float | None, message: str = "too many requests", *, slow: bool = False
    ) -> None:
        super().__init__(message)
        self.wait = wait
        # It never answered. Asking the same model again would likely cost the same time.
        self.slow = slow


class Provider(Protocol):
    catalog: Catalog

    async def models(self) -> list[str]:
        """The models on offer. Raises ProviderError if the connector is missing or broken."""
        ...

    async def send(self, ask: Ask) -> Raw: ...
