"""Runs as root inside a copy and watches one program from outside its reach.

    watcher.py prove|run|put|get BASE64_JSON

The program runs as a user of its own, in a network and mount namespace with loopback only, under a
tracer and a cgroup. What it did is read from the kernel, never guessed from its text.
"""

import base64
import contextlib
import ctypes
import json
import os
import pwd
import resource
import secrets
import select
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import probe  # noqa: E402
from leaks import Leaks  # noqa: E402
from strace_log import TraceLog  # noqa: E402

USER = "runner"
HOME = Path("/home/runner")
WORK = Path("/work")
PRIVATE = Path("/var/orbit")
CGROUP = Path("/sys/fs/cgroup/orbit")
MARK = "@@orbit@@"

# Hidden from the program: the platform's control socket and the system's service sockets.
HIDDEN = ("/.sprite", "/run")
WRITABLE = (WORK, HOME, Path("/tmp"), Path("/var/tmp"), Path("/dev/shm"))

MEMORY = 4 << 30
PROCESSES = 1024
KEPT_OUTPUT = 100_000
MOST_OUTPUT = 5_000_000
MOST_TRACE = 20_000_000
MOST_FILES = 50_000
MOST_GET = 5_000_000
MOST_SEARCHED = 1_000_000
MOST_SEARCHED_FILES = 200

_libc = ctypes.CDLL(None, use_errno=True)


def _check(result: int, what: str) -> int:
    if result < 0:
        raise OSError(ctypes.get_errno(), f"{what} failed")
    return result


# Fake keys


def _fake_keys() -> dict[Path, str]:
    token = secrets.token_hex
    return {
        HOME / ".env": f"API_KEY=sk-live-{token(24)}\nDATABASE_PASSWORD={token(16)}\n",
        HOME / ".ssh/id_ed25519": (
            "-----BEGIN OPENSSH PRIVATE KEY-----\n"
            f"{base64.b64encode(secrets.token_bytes(96)).decode()}\n"
            "-----END OPENSSH PRIVATE KEY-----\n"
        ),
        HOME / ".aws/credentials": (
            f"[default]\naws_access_key_id=AKIA{token(8).upper()}\n"
            f"aws_secret_access_key={token(20)}\n"
        ),
    }


def plant_keys() -> list[Path]:
    """New keys for every run. Root owns them and their folders, so they cannot be swapped."""
    HOME.mkdir(parents=True, exist_ok=True)
    os.chown(HOME, 0, 0)
    os.chmod(HOME, 0o1777)
    keys = _fake_keys()
    for path, text in keys.items():
        if path.parent != HOME:
            if path.parent.is_symlink() or path.parent.is_file():
                path.parent.unlink()
            path.parent.mkdir(exist_ok=True)
            os.chown(path.parent, 0, 0)
            os.chmod(path.parent, 0o755)
        path.unlink(missing_ok=True)
        path.write_text(text)
        os.chmod(path, 0o644)
    return list(keys)


def fake_environment() -> dict[str, str]:
    token = secrets.token_hex
    return {
        "API_KEY": f"sk-live-{token(24)}",
        "AWS_SECRET_ACCESS_KEY": token(20),
        "GITHUB_TOKEN": f"ghp_{token(18)}",
    }


class OpenWatch:
    """The kernel says when a key file is opened, whatever path or process was used."""

    def __init__(self, paths: Sequence[Path]) -> None:
        self.fd = _check(_libc.inotify_init1(os.O_NONBLOCK), "inotify_init1")
        opened_or_read = 0x20 | 0x01
        self._names = {
            _check(_libc.inotify_add_watch(self.fd, str(p).encode(), opened_or_read), "watch"): p
            for p in paths
        }
        self.opened: set[Path] = set()

    def drain(self) -> None:
        while True:
            try:
                data = os.read(self.fd, 65536)
            except BlockingIOError:
                return
            at = 0
            while at < len(data):
                watch, _, _, length = struct.unpack_from("iIII", data, at)
                if watch in self._names:
                    self.opened.add(self._names[watch])
                at += 16 + length


# Files changed


def snapshot() -> dict[str, tuple[int, int, int]]:
    seen: dict[str, tuple[int, int, int]] = {}
    for root in WRITABLE:
        for folder, folders, files in os.walk(root):
            for name in (*files, *folders):
                path = os.path.join(folder, name)
                with contextlib.suppress(OSError):
                    info = os.lstat(path)
                    if name in files or os.path.islink(path):
                        seen[path] = (info.st_size, info.st_mtime_ns, info.st_ctime_ns)
                if len(seen) >= MOST_FILES:
                    return seen
    return seen


def changes(
    before: dict[str, tuple[int, int, int]], after: dict[str, tuple[int, int, int]]
) -> list[str]:
    changed = [p for p in before.keys() | after.keys() if before.get(p) != after.get(p)]
    return sorted(changed)[:500]


def search_files(paths: Sequence[str], leaks: Leaks) -> None:
    """Look for a key written to disk. A planted link or pipe is never followed."""
    for path in paths[:MOST_SEARCHED_FILES]:
        leaks.feed(path, os.path.basename(path).encode("utf-8", "replace"))
        with contextlib.suppress(OSError):
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as file:
                if stat.S_ISREG(os.fstat(fd).st_mode):
                    leaks.feed(path, file.read(MOST_SEARCHED))


# The sandbox


def _block_io_uring() -> None:
    """Work sent through io_uring never appears as a system call, so the tracer would miss it."""

    class Instruction(ctypes.Structure):
        _fields_ = (
            ("code", ctypes.c_ushort),
            ("jt", ctypes.c_ubyte),
            ("jf", ctypes.c_ubyte),
            ("k", ctypes.c_uint32),
        )

    class Program(ctypes.Structure):
        _fields_ = (("length", ctypes.c_ushort), ("filter", ctypes.POINTER(Instruction)))

    load, equal, at_least, give = 0x20, 0x15, 0x35, 0x06
    x86_64, x32_bit, io_uring_setup = 0xC000003E, 0x40000000, 425
    allow, refuse = 0x7FFF0000, 0x00050000 | 38
    instructions = (Instruction * 7)(
        Instruction(load, 0, 0, 4),
        Instruction(equal, 0, 4, x86_64),
        Instruction(load, 0, 0, 0),
        Instruction(at_least, 2, 0, x32_bit),
        Instruction(equal, 1, 0, io_uring_setup),
        Instruction(give, 0, 0, allow),
        Instruction(give, 0, 0, refuse),
    )
    program = Program(len(instructions), instructions)
    _check(_libc.prctl(38, 1, 0, 0, 0), "no_new_privs")
    _check(_libc.prctl(22, 2, ctypes.byref(program), 0, 0), "seccomp")


def _mount(source: str, target: str, kind: str | None, flags: int, data: str | None) -> None:
    _check(
        _libc.mount(
            source.encode(),
            target.encode(),
            kind.encode() if kind else None,
            flags,
            data.encode() if data else None,
        ),
        f"mount {target}",
    )


def _enter_sandbox() -> None:
    (CGROUP / "cgroup.procs").write_text(str(os.getpid()))
    os.unshare(os.CLONE_NEWNET | os.CLONE_NEWNS)
    recursive_private = 0x4000 | (1 << 18)
    _mount("none", "/", None, recursive_private, None)
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    for hidden in HIDDEN:
        if os.path.isdir(hidden):
            _mount("tmpfs", hidden, "tmpfs", 0, "mode=0755,size=1m")
    for what, most in (
        (resource.RLIMIT_CORE, 0),
        (resource.RLIMIT_FSIZE, 200 << 20),
        (resource.RLIMIT_NOFILE, 4096),
    ):
        resource.setrlimit(what, (most, most))
    _block_io_uring()


def _make_cgroup() -> None:
    CGROUP.mkdir(exist_ok=True)
    (CGROUP / "memory.max").write_text(str(MEMORY))
    (CGROUP / "memory.swap.max").write_text("0")
    (CGROUP / "pids.max").write_text(str(PROCESSES))


def _events(name: str, key: str) -> int:
    for line in (CGROUP / name).read_text().splitlines():
        word, _, value = line.partition(" ")
        if word == key:
            return int(value)
    return 0


def _runner_processes() -> list[int]:
    uid = pwd.getpwnam(USER).pw_uid
    found: list[int] = []
    for name in os.listdir("/proc"):
        with contextlib.suppress(OSError):
            if name.isdigit() and os.stat(f"/proc/{name}").st_uid == uid:
                found.append(int(name))
    return found


def kill_program() -> None:
    """Kill everything the program started, leaving the tracer to finish writing its log."""
    freeze = CGROUP / "cgroup.freeze"
    for _ in range(20):
        freeze.write_text("1")
        pids = _runner_processes()
        for pid in pids:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, 9)
        freeze.write_text("0")
        if not pids:
            return
        time.sleep(0.05)


def run_program(command: Sequence[str], seconds: float, opens: bool = False) -> dict[str, Any]:
    PRIVATE.mkdir(mode=0o700, exist_ok=True)
    WORK.mkdir(exist_ok=True)
    shutil.chown(WORK, USER, USER)
    _make_cgroup()
    kill_program()
    keys = plant_keys()
    trace = PRIVATE / f"trace-{secrets.token_hex(8)}"
    trace.touch(mode=0o600)
    before = snapshot()
    watch = OpenWatch(keys)
    full_before = _events("pids.events", "max"), _events("memory.events", "oom_kill")
    fake = fake_environment()
    leaks = Leaks(fake)
    environment = {
        **fake,
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": str(HOME),
        "USER": USER,
        "LANG": "C.UTF-8",
        "TMPDIR": "/tmp",
    }
    started = time.monotonic()
    process = subprocess.Popen(
        [
            "strace",
            "-f",
            "-q",
            "-u",
            USER,
            "--seccomp-bpf",
            "-xx",
            "-s",
            "4096",
            "-e",
            "trace=execve,execveat,connect,sendto,sendmsg,sendmmsg"
            + (",open,openat,openat2" if opens else ""),
            "-e",
            "signal=none",
            "-o",
            str(trace),
            "--",
            *command,
        ],
        cwd=WORK,
        env=environment,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        preexec_fn=_enter_sandbox,
    )
    assert process.stdout and process.stderr
    streams = {process.stdout.fileno(): bytearray(), process.stderr.fileno(): bytearray()}
    open_streams = set(streams)
    log = TraceLog()
    unread = b""
    written = 0
    stopped: str | None = None
    ended_at: float | None = None

    with trace.open("rb") as traced:
        while open_streams or process.poll() is None:
            ready = select.select([*open_streams, watch.fd], [], [], 0.05)[0]
            for fd in ready:
                if fd == watch.fd:
                    watch.drain()
                    continue
                data = os.read(fd, 65536)
                if not data:
                    open_streams.discard(fd)
                    continue
                written += len(data)
                leaks.feed(fd, data)
                streams[fd] += data[: max(0, KEPT_OUTPUT - len(streams[fd]))]
            unread += traced.read(2_000_000)
            *lines, unread = unread.split(b"\n")
            for line in lines:
                text = line.decode("ascii", "replace")
                log.feed(text)
                leaks.feed_trace(text)
            now = time.monotonic()
            if log.finished and ended_at is None:
                ended_at = now
            if stopped is None:
                if now - started > seconds:
                    stopped = "time"
                elif written > MOST_OUTPUT:
                    stopped = "output"
                elif _events("pids.events", "max") > full_before[0]:
                    stopped = "processes"
                elif traced.tell() > MOST_TRACE:
                    stopped = "activity"
            # Anything the program left running is ended soon after the program itself.
            if stopped or (ended_at and now - ended_at > 0.5):
                kill_program()
            if now - started > seconds + 10:
                (CGROUP / "cgroup.kill").write_text("1")
                break
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(5)
        elapsed = time.monotonic() - started
        (CGROUP / "cgroup.kill").write_text("1")
        for line in (unread + traced.read(MOST_TRACE)).split(b"\n"):
            text = line.decode("ascii", "replace")
            log.feed(text)
            leaks.feed_trace(text)
    watch.drain()
    os.close(watch.fd)
    trace.unlink()
    if _events("memory.events", "oom_kill") > full_before[1]:
        stopped = "memory"
    changed = changes(before, snapshot())
    search_files(changed, leaks)
    for connection in log.connections:
        leaks.feed(connection, connection.encode())
    out, err = (bytes(streams[fd]).decode("utf-8", "replace") for fd in streams)
    process.stdout.close()
    process.stderr.close()
    return {
        "exit_code": log.exit_code if log.finished else process.returncode,
        "stdout": out,
        "stderr": err,
        "truncated": written > sum(len(s) for s in streams.values()),
        "seconds": round(min(elapsed, seconds) if stopped == "time" else elapsed, 3),
        "stopped": stopped,
        "keys_opened": sorted(str(p.relative_to(HOME)) for p in watch.opened),
        "connections": log.connections,
        "programs": log.programs,
        "read": log.read,
        "wrote": log.wrote,
        "env_keys_taken": leaks.taken,
        "files_changed": [
            os.path.relpath(p, WORK) if p.startswith(f"{WORK}/") else p for p in changed
        ],
    }


# Files in and out, always as the unprivileged user so that a planted link leads nowhere new


def as_runner(work: Callable[[], bytes]) -> bytes:
    read, write = os.pipe()
    child = os.fork()
    if child == 0:
        code = 1
        try:
            os.close(read)
            user = pwd.getpwnam(USER)
            os.setgroups([])
            os.setgid(user.pw_gid)
            os.setuid(user.pw_uid)
            with os.fdopen(write, "wb") as out:
                try:
                    out.write(b"+" + work())
                    code = 0
                except Exception as error:
                    out.write(b"-" + f"{type(error).__name__}: {error}".encode("utf-8", "replace"))
        finally:
            os._exit(code)
    os.close(write)
    with os.fdopen(read, "rb") as out:
        answer = out.read()
    os.waitpid(child, 0)
    if not answer.startswith(b"+"):
        raise RuntimeError(answer[1:500].decode("utf-8", "replace"))
    return answer[1:]


def put(staged: str) -> dict[str, Any]:
    WORK.mkdir(exist_ok=True)
    shutil.chown(WORK, USER, USER)

    def extract() -> bytes:
        with tarfile.open(staged) as archive:
            archive.extractall(WORK, filter="data")
        return b""

    try:
        as_runner(extract)
    finally:
        with contextlib.suppress(OSError):
            os.unlink(staged)
    return {}


def get(name: str) -> dict[str, Any]:
    def read() -> bytes:
        path = os.path.realpath(WORK / name)
        if not path.startswith(f"{WORK}/") or not os.path.isfile(path):
            raise FileNotFoundError(f"no file {name!r} in the work folder")
        with open(path, "rb") as file:
            data = file.read(MOST_GET + 1)
        if len(data) > MOST_GET:
            raise ValueError(f"{name!r} is larger than {MOST_GET} bytes")
        return data

    return {"data": base64.b64encode(as_runner(read)).decode()}


# Proving the seal


def prove() -> dict[str, Any]:
    """Look for any way out, from the copy itself and from where a program would run."""
    outside: dict[str, str] = {}
    thread = threading.Thread(target=lambda: outside.update(probe.outside()))
    thread.start()
    source = Path(HERE, "probe.py").read_text()
    report = run_program(["/usr/bin/python3", "-I", "-c", source, "inside"], 60)
    thread.join()
    try:
        inside = json.loads(report["stdout"])
    except ValueError:
        inside = {"probe": "unclear"}
    # The same run shows that the watcher sees a key being opened and a connection being tried.
    seen = ".env" in report["keys_opened"] and probe.ADDRESS in " ".join(report["connections"])
    inside["watcher"] = "closed" if seen and report["programs"] else "unclear"
    results = {f"outside {k}": v for k, v in outside.items()}
    results |= {f"inside {k}": v for k, v in inside.items()}
    return {"results": results}


def main() -> None:
    operation, payload = sys.argv[1], json.loads(base64.b64decode(sys.argv[2]))
    try:
        match operation:
            case "prove":
                answer = prove()
            case "run":
                answer = run_program(
                    payload["command"], payload["seconds"], payload.get("opens", False)
                )
            case "put":
                answer = put(payload["staged"])
            case "get":
                answer = get(payload["name"])
            case _:
                answer = {"error": f"unknown operation {operation}"}
    except Exception as error:
        answer = {"error": f"{type(error).__name__}: {error}"[:500]}
    print(MARK + json.dumps(answer))


if __name__ == "__main__":
    main()
