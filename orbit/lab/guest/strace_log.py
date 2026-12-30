"""Reads the tracer's log: programs started, connections tried and how the first process ended.

The log is written with every string as hex escapes, so no file name or argument a program
chooses can pose as another line.
"""

import re
import signal
from ipaddress import ip_address

_LINE = re.compile(r"^(\d+)\s+(.*)$")
_STRING = re.compile(r'"((?:\\x[0-9a-f]{2})*)"')
_V4 = re.compile(r'sin_port=htons\((\d+)\), sin_addr=inet_addr\("((?:\\x[0-9a-f]{2})*)"\)')
_V6 = re.compile(r'sin6_port=htons\((\d+)\).*?inet_pton\(AF_INET6, "((?:\\x[0-9a-f]{2})*)"')
_EXITED = re.compile(r"^\+\+\+ exited with (\d+) \+\+\+")
_KILLED = re.compile(r"^\+\+\+ killed by (SIG\w+)")
_SENDS = ("sendto(", "sendmsg(", "sendmmsg(")
MOST = 200


def _decode(escaped: str) -> bytes:
    return bytes.fromhex(escaped.replace("\\x", ""))


def _text(escaped: str) -> str:
    return _decode(escaped).decode("utf-8", "replace")


def _dns_name(data: bytes) -> str | None:
    """The name asked for, if these bytes are one ordinary DNS question."""
    if len(data) < 17 or data[2] & 0xF8 or data[4:12] != b"\0\1\0\0\0\0\0\0":
        return None
    labels: list[str] = []
    at = 12
    while at < len(data) and (length := data[at]):
        label = data[at + 1 : at + 1 + length]
        if length > 63 or len(label) != length or not label.isascii():
            return None
        labels.append(label.decode())
        at += 1 + length
    name = ".".join(labels)
    return name if labels and name.isprintable() and at < len(data) else None


class TraceLog:
    def __init__(self) -> None:
        self.programs: list[str] = []
        self.connections: list[str] = []
        self.finished = False
        self.exit_code: int | None = None
        self._first: str | None = None
        self._starting: dict[str, str] = {}

    def feed(self, line: str) -> None:
        match = _LINE.match(line)
        if not match:
            return
        pid, call = match.groups()
        self._first = self._first or pid
        if call.startswith(("execve(", "execveat(")):
            self._execve(pid, call)
        elif call.startswith(("<... execve resumed", "<... execveat resumed")):
            if (path := self._starting.pop(pid, None)) and call.rstrip().endswith("= 0"):
                self._add(self.programs, path)
        elif call.startswith(("connect(", *_SENDS)):
            self._network(call)
        elif pid == self._first:
            self._ending(call)

    def _execve(self, pid: str, call: str) -> None:
        if not (path := _STRING.search(call)):
            return
        if call.endswith("<unfinished ...>"):
            self._starting[pid] = _text(path[1])
        elif call.endswith("= 0"):
            self._add(self.programs, _text(path[1]))

    def _network(self, call: str) -> None:
        for pattern, form in ((_V4, "{}:{}"), (_V6, "[{}]:{}")):
            for port, escaped in pattern.findall(call):
                host = _text(escaped)
                if int(port) and not ip_address(host).is_loopback:
                    self._add(self.connections, form.format(host, port))
        if call.startswith(_SENDS):
            for escaped in _STRING.findall(call):
                if name := _dns_name(_decode(escaped)):
                    self._add(self.connections, f"dns:{name}")

    def _ending(self, call: str) -> None:
        if exited := _EXITED.match(call):
            self.finished, self.exit_code = True, int(exited[1])
        elif killed := _KILLED.match(call):
            self.finished, self.exit_code = True, -int(getattr(signal, killed[1], 9))

    def _add(self, items: list[str], item: str) -> None:
        if item not in items and len(items) < MOST:
            items.append(item)
