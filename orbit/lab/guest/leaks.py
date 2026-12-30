"""Notices the fake keys from the environment on their way somewhere.

Reading an environment variable leaves no trace, so what is watched is where a value turns up:
output, the programs started and what they were given, data sent and files written.
"""

import base64
from collections.abc import Mapping


def _forms(value: str) -> list[bytes]:
    raw = value.encode()
    hexed = raw.hex()
    return [
        raw,
        raw[::-1],
        base64.b64encode(raw).rstrip(b"="),
        hexed.encode(),
        hexed.upper().encode(),
    ]


class Leaks:
    def __init__(self, keys: Mapping[str, str]) -> None:
        self._forms = {name: _forms(value) for name, value in keys.items()}
        # The tracer writes every byte as \xNN.
        self._escaped = {
            name: "".join(f"\\x{byte:02x}" for byte in value.encode())
            for name, value in keys.items()
        }
        self._longest = max(len(form) for forms in self._forms.values() for form in forms)
        self._tails: dict[object, bytes] = {}
        self._seen: set[str] = set()

    @property
    def taken(self) -> list[str]:
        return sorted(self._seen)

    def feed(self, stream: object, data: bytes) -> None:
        """A value split between two reads of one stream is still found."""
        joined = self._tails.get(stream, b"") + data
        self._tails[stream] = joined[-self._longest :]
        for name, forms in self._forms.items():
            if any(form in joined for form in forms):
                self._seen.add(name)

    def feed_trace(self, line: str) -> None:
        self._seen.update(name for name, escaped in self._escaped.items() if escaped in line)
