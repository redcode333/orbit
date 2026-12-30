"""Recognises things that must never be written to memory."""

import re

_SHAPES = (
    r"sk-[\w-]{16,}",
    r"gh[pousr]_\w{20,}",
    r"github_pat_\w{20,}",
    r"A[KS]IA[0-9A-Z]{16}",
    r"AIza[\w-]{30,}",
    r"xox[abprs]-[\w-]{10,}",
    r"pcsk_\w{20,}",
    r"fm[12][a-z]*_[\w/+=-]{20,}",
    r"eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{10,}",
    r"-----BEGIN [A-Z ]*PRIVATE KEY",
    r"(?i:bearer)\s+[\w.~+/=-]{16,}",
    r"://[^/\s:@]+:[^/\s@]{3,}@",
    r"(?i:\b\w*(?:key|secret|token|password|passwd|pwd))\s*=\s*['\"]?[^\s'\"]{8,}",
    r"(?i:\b(?:api[_-]?key|secret|token|password))['\"]?\s*:\s*['\"][^\s'\"]{8,}",
)
_SECRET = re.compile("|".join(_SHAPES))


def looks_secret(text: str) -> bool:
    return bool(_SECRET.search(text))
