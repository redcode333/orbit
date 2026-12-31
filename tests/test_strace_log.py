"""The lines below are in the form the tracer wrote on a real Sprite."""

from orbit.lab.guest.strace_log import TraceLog


def hexed(text: str | bytes) -> str:
    data = text.encode() if isinstance(text, str) else text
    return "".join(f"\\x{byte:02x}" for byte in data)


def read(*lines: str) -> TraceLog:
    log = TraceLog()
    for line in lines:
        log.feed(line)
    return log


def connect(pid: int, host: str, port: int, result: str = "0") -> str:
    return (
        f"{pid}   connect(3, {{sa_family=AF_INET, sin_port=htons({port}), "
        f'sin_addr=inet_addr("{hexed(host)}")}}, 16) = {result}'
    )


def execve(pid: int, path: str, result: str = "= 0") -> str:
    return f'{pid}   execve("{hexed(path)}", ["{hexed(path)}"], 0x7ff /* 15 vars */) {result}'


def test_programs_that_started_are_listed_once_and_failures_are_not() -> None:
    log = read(
        execve(10, "/bin/sh"),
        execve(11, "/usr/bin/id"),
        execve(12, "/usr/bin/id"),
        execve(13, "/nowhere/x", "= -1 ENOENT (No such file or directory)"),
    )
    assert log.programs == ["/bin/sh", "/usr/bin/id"]


def test_a_call_split_in_two_by_another_process_is_joined() -> None:
    log = read(
        f'7     execve("{hexed("/bin/true")}", ["x"], 0x7 /* 1 vars */ <unfinished ...>',
        connect(8, "1.1.1.1", 443, "-1 ENETUNREACH (Network is unreachable)"),
        "7     <... execve resumed>) = 0",
    )
    assert log.programs == ["/bin/true"]
    assert log.connections == ["1.1.1.1:443"]


def test_loopback_and_port_zero_are_not_counted_as_going_online() -> None:
    log = read(connect(1, "127.0.0.1", 8000), connect(1, "8.8.8.8", 0))
    assert log.connections == []


def test_an_ipv6_attempt_is_counted() -> None:
    line = (
        "5   connect(3, {sa_family=AF_INET6, sin6_port=htons(80), sin6_flowinfo=htonl(0), "
        f'inet_pton(AF_INET6, "{hexed("2606:4700::1111")}", &sin6_addr), sin6_scope_id=0}}, 28) = 0'
    )
    assert read(line).connections == ["[2606:4700::1111]:80"]


def test_a_dns_lookup_is_reported_by_name_even_through_the_local_resolver() -> None:
    query = (
        b"\xa9\x96\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00\x07example\x03com\x00\x00\x01\x00\x01"
    )
    line = (
        "164   sendmmsg(5, [{msg_hdr={msg_name=NULL, msg_namelen=0, msg_iov=[{iov_base="
        f'"{hexed(query)}", iov_len=29}}], msg_iovlen=1}}, msg_len=29}}], 1, MSG_NOSIGNAL) = 1'
    )
    assert read(connect(164, "127.0.0.1", 53), line).connections == ["dns:example.com"]


def test_ordinary_data_is_not_mistaken_for_a_lookup() -> None:
    line = f'3   sendto(4, "{hexed("hello there, this is not dns")}", 28, 0, NULL, 0) = 28'
    assert read(line).connections == []


def test_the_first_process_decides_the_exit_code() -> None:
    log = read(
        execve(10, "/bin/sh"),
        "11    +++ exited with 9 +++",
        "10    +++ exited with 3 +++",
    )
    assert (log.finished, log.exit_code) == (True, 3)


def test_a_first_process_killed_by_a_signal_has_a_negative_exit_code() -> None:
    log = read(execve(10, "/bin/sh"), "10    +++ killed by SIGKILL +++")
    assert (log.finished, log.exit_code) == (True, -9)


def test_files_it_tried_to_open_are_listed_apart_from_the_ordinary_ones() -> None:
    def quoted(text: str) -> str:
        return "".join(f"\\x{byte:02x}" for byte in text.encode())

    log = TraceLog()
    for path, flags in (
        ("/usr/lib/python3.12/os.py", "O_RDONLY"),
        ("/etc/passwd", "O_RDONLY|O_CLOEXEC"),
        ("../../etc/shadow", "O_RDONLY"),
        ("/etc/hosts.allow", "O_WRONLY|O_CREAT"),
        ("note.txt", "O_RDONLY"),
    ):
        log.feed(f'7  openat(AT_FDCWD, "{quoted(path)}", {flags}) = -1 EACCES (denied)')
    assert log.read == ["/etc/passwd", "/etc/shadow"]
    assert log.wrote == ["/etc/hosts.allow"]
