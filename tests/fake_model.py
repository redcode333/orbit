"""A provider that answers from a script, without any network."""

import asyncio
from collections.abc import Callable

from orbit.brain.gemini import CATALOG
from orbit.brain.provider import Ask, Raw

Answer = str | Raw | Exception | Callable[[Ask], str]


class FakeProvider:
    catalog = CATALOG

    def __init__(self, *answers: Answer) -> None:
        self.answers = list(answers)
        self.asked: list[Ask] = []
        self.hang = False
        self.cancelled = 0
        self.running = 0
        self.most_running = 0
        self.broken: Exception | None = None
        # Used when the script has run out.
        self.otherwise: Answer = "{}"

    async def models(self) -> list[str]:
        if self.broken:
            raise self.broken
        return [model.name for model in self.catalog.models]

    async def send(self, ask: Ask) -> Raw:
        self.asked.append(ask)
        self.running += 1
        self.most_running = max(self.most_running, self.running)
        try:
            await asyncio.sleep(3600 if self.hang else 0.005)
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        finally:
            self.running -= 1
        answer = self.answers.pop(0) if self.answers else self.otherwise
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, Raw):
            return answer
        text = answer(ask) if callable(answer) else answer
        return Raw(text=text, input_tokens=10, output_tokens=5)
