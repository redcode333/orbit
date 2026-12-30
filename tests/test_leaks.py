import base64

from orbit.lab.guest.leaks import Leaks

SECRET = "ghp_0123456789abcdef"


def leaks() -> Leaks:
    return Leaks({"GITHUB_TOKEN": SECRET, "API_KEY": "sk-live-unrelated-value"})


def test_a_key_in_the_output_is_seen_even_when_cut_in_two() -> None:
    watch = leaks()
    watch.feed("out", b"here it is: ghp_01234")
    watch.feed("err", b"noise")
    watch.feed("out", b"56789abcdef\n")
    assert watch.taken == ["GITHUB_TOKEN"]


def test_a_simply_disguised_key_is_seen() -> None:
    for disguised in (
        base64.b64encode(SECRET.encode()),
        SECRET.encode().hex().encode(),
        SECRET[::-1].encode(),
    ):
        watch = leaks()
        watch.feed("out", b"x " + disguised + b" y")
        assert watch.taken == ["GITHUB_TOKEN"], disguised


def test_a_key_in_the_tracers_log_is_seen() -> None:
    watch = leaks()
    escaped = "".join(f"\\x{byte:02x}" for byte in f"leak.{SECRET}".encode())
    watch.feed_trace(f'12 execve("x", ["{escaped}"], 0x0 /* 5 vars */) = 0')
    assert watch.taken == ["GITHUB_TOKEN"]


def test_nothing_is_seen_when_nothing_is_taken() -> None:
    watch = leaks()
    watch.feed("out", b"GITHUB_TOKEN is set")
    assert watch.taken == []
