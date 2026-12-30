"""What one company offers: which models, what each accepts, what to fall back to and the price."""

from datetime import date

from orbit.models import Frozen

# From lightest to hardest thinking.
LEVELS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")


class Price(Frozen):
    """US dollars for a million tokens, from `since` on. Output includes thinking."""

    since: date
    input: float
    output: float


class Model(Frozen):
    name: str
    levels: tuple[str, ...]
    prices: tuple[Price, ...]


class Catalog(Frozen):
    # Best first. A busy model is replaced by the next one down.
    models: tuple[Model, ...]
    # The model each role starts with.
    defaults: dict[str, str]

    def find(self, name: str) -> Model | None:
        return next((model for model in self.models if model.name == name), None)

    def chain(self, first: str) -> tuple[str, ...]:
        names = tuple(model.name for model in self.models)
        if first in names:
            return names[names.index(first) :]
        return (first, *names[-1:])

    def level(self, name: str, wanted: str) -> str:
        """The level the model accepts that is nearest to the one wanted."""
        model = self.find(name)
        if model is None or wanted in model.levels:
            return wanted
        place = LEVELS.index(wanted)
        return min(model.levels, key=lambda level: abs(LEVELS.index(level) - place))

    def cost(self, name: str, input_tokens: int, output_tokens: int, on: date) -> float:
        """A model with no known price is counted at the dearest, so the limit still holds."""
        model = self.find(name)
        known = [model] if model else list(self.models)
        prices = [[p for p in m.prices if p.since <= on][-1] for m in known]
        return max((input_tokens * p.input + output_tokens * p.output) / 1_000_000 for p in prices)
