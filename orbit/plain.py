"""A result in words a person can read, without asking a model to retell it."""

from typing import cast


def answer(value: object) -> str:
    """A result on its own: each named part gets a line."""
    if isinstance(value, dict) and value:
        pairs = cast("dict[str, object]", value).items()
        return "".join(f"\n  {k.replace('_', ' ')}: {_inside(v)}" for k, v in pairs)
    return f" {plain(cast(object, value))}"


def plain(value: object) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:.2f}"
    if value is None or value == [] or value == {}:
        return "nothing"
    if isinstance(value, dict):
        pairs = cast("dict[str, object]", value).items()
        return ", ".join(
            f"{k.replace('_', ' ')} {_inside(v)}" for k, v in pairs if v not in (None, [], {})
        )
    if isinstance(value, list):
        items = cast("list[object]", value)
        if all(isinstance(item, dict) for item in items):
            return "; ".join(plain(item) for item in items)
        return ", ".join(_inside(v) for v in items)
    return str(value)


def _inside(value: object) -> str:
    said = plain(value)
    nested = isinstance(value, dict | list) and said != "nothing"
    return f"({said})" if nested else said
