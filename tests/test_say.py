from datetime import UTC, datetime

from orbit.models import Event
from orbit.say import in_words


def event(kind: str, **data: str | int | float | None) -> Event:
    return Event(id=1, job_id="j", kind=kind, data=data, time=datetime.now(UTC))


def test_events_are_said_in_plain_words() -> None:
    assert in_words(event("task_added", helper="builder", key="build")) == "Builder: task added"
    assert "waiting for the AI" in in_words(event("waiting_for_ai", role="scout", seconds=4.2))
    switched = event("model_switched", role="builder", model="b", instead_of="a")
    assert "switched to b" in in_words(switched)
    opened = event("copy_opened", helper="breaker", sprite="lab2-orbit-x", seconds=1.5)
    assert in_words(opened) == "Breaker: copy lab2-orbit-x opened (1.5s)"
    assert "1234 tokens" in in_words(
        event("model_called", role="orbit", model="m", tokens=1234, seconds=2.0)
    )
    assert "memory is off" in in_words(event("memory_off"))


def test_an_event_nobody_described_is_still_shown() -> None:
    assert "something_new" in in_words(event("something_new", text="hello"))


def test_text_from_elsewhere_cannot_move_the_cursor() -> None:
    said = in_words(event("progress", helper="scout", text="\x1b[2Jgone\nnext"))
    assert "\x1b" not in said and "\n" not in said
