"""Which company's models Orbit thinks with. Any one of them is enough."""

from collections.abc import Callable

import httpx

from orbit.brain.catalog import Catalog
from orbit.brain.claude import CATALOG as CLAUDE
from orbit.brain.claude import Claude
from orbit.brain.gemini import CATALOG as GEMINI
from orbit.brain.gemini import Gemini
from orbit.brain.openai import CATALOG as OPENAI
from orbit.brain.openai import OpenAI
from orbit.brain.openrouter import CATALOG as OPENROUTER
from orbit.brain.openrouter import OpenRouter
from orbit.brain.provider import Provider

# By the connector's name, in the order they are looked for. Gemini is the one run live.
COMPANIES: dict[str, tuple[Catalog, Callable[[str, httpx.AsyncClient], Provider]]] = {
    "gemini": (GEMINI, Gemini),
    # The Claude SDK brings its own HTTP client.
    "anthropic": (CLAUDE, lambda base, http: Claude(base)),
    "openrouter": (OPENROUTER, OpenRouter),
    "openai": (OPENAI, OpenAI),
}


def choose(
    found: dict[str, str], gateway: str, company: str = "", connector: str = ""
) -> tuple[str, str]:
    """The company to use and the address of its connector.

    `connector` is "provider/connection_id", for connections the gateway's list leaves out.
    """
    if company and company not in COMPANIES:
        raise ValueError(f"brain_company must be one of {', '.join(COMPANIES)}")
    if connector:
        if not company:
            raise ValueError("brain_connector needs brain_company beside it")
        return company, f"{gateway}/{connector}"
    for name in [company] if company else COMPANIES:
        if name in found:
            return name, found[name]
    wanted = company or "model"
    raise ValueError(f"no {wanted} connector admits this Sprite, so there is no brain")
