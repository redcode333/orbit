"""One JSON call to a model company through its connector, with failures sorted for the brain."""

from typing import Any, cast

import httpx

from orbit.brain.provider import ProviderError, TooBusy

# Overloaded or over a limit: worth asking again.
BUSY = (408, 429, 500, 502, 503, 504, 529)
# Fly's gateway gives up at about 125 seconds.
SECONDS = 120.0


async def call(
    http: httpx.AsyncClient, name: str, method: str, url: str, **request: Any
) -> dict[str, Any]:
    try:
        response = await http.request(method, url, timeout=SECONDS, **request)
    except httpx.TimeoutException:
        raise TooBusy(None, f"{name} gave no answer in {SECONDS:g} seconds", slow=True) from None
    except httpx.HTTPError as error:
        raise ProviderError(f"could not reach {name}: {type(error).__name__}") from None
    try:
        found: dict[str, Any] = response.json()
    except ValueError:
        found = {"error": {"message": response.text[:200]}}
    # Some report a failure inside a successful reply.
    problem: Any = found.get("error")
    if not response.is_error and not problem:
        return found
    detail = cast("dict[str, Any]", problem if isinstance(problem, dict) else {"message": problem})
    code = response.status_code
    if not response.is_error and isinstance(detail.get("code"), int):
        code = cast("int", detail["code"])
    message = f"{name} said {code}: {str(detail.get('message', ''))[:300]}"
    # A spent balance is also a 429, and waiting does not mend it.
    if code in BUSY and detail.get("code") != "insufficient_quota":
        after = response.headers.get("Retry-After", "")
        raise TooBusy(float(after) if after.isdigit() else None, message)
    raise ProviderError(message)
