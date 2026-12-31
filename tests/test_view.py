"""The panel shows what the events say and nothing they do not."""

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta

from orbit.helpers.results import Built, Judged, Scored
from orbit.models import Event
from orbit.view import public_text, replay, view


def events(*made: tuple[str, Mapping[str, str | int | float | None]]) -> list[Event]:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    return [
        Event(id=n, job_id="j1", kind=kind, data=dict(data), time=start + timedelta(seconds=n))
        for n, (kind, data) in enumerate(made, 1)
    ]


def test_a_reply_keeps_its_source_links() -> None:
    summary = 'Yes.\nSources:\n- https://example.org/a: "so it is"'
    found = view(
        events(
            ("job_created", {"request": "is it?"}),
            ("job_state", {"state": "done", "summary": summary, "why": None}),
        )
    )
    assert found["state"] == "done"
    assert [m["text"] for m in found["messages"]] == ["is it?", summary]
    assert found["helpers"] == []


def test_helpers_results_and_checks() -> None:
    built = Built(name="Builder 1", program="def f(): pass", passed=2, total=2, tries=1)
    scored = Scored(name="Builder 1", program="p", passed=3, total=3, seconds=0.1)
    judged = Judged(ranked=(scored,), cases=(), checked=(), dropped=0)
    task = {"task": "t", "helper": "builder", "name": "Builder 1"}
    found = view(
        events(
            ("job_created", {"request": "build"}),
            ("task_added", {**task, "key": "builder-1-r1"}),
            ("task_state", {**task, "state": "running", "why": None}),
            ("finding_posted", {**task, "type": "result", "text": built.model_dump_json()}),
            ("task_state", {**task, "state": "done", "why": None}),
            (
                "finding_posted",
                {"helper": "judge", "type": "result", "text": judged.model_dump_json()},
            ),
        )
    )
    assert found["helpers"] == [{"name": "Builder 1", "kind": 1, "face": "done"}]
    said = [m["text"] for m in found["messages"]]
    assert "My program passes 2 of 2 examples." in said
    assert "Builder 1 passed 3 of 3 cases. Plain code ran them." in said


def test_a_question_is_open_until_it_is_answered() -> None:
    asked = [
        ("job_created", {"request": "x"}),
        ("question_asked", {"text": "Which one?"}),
        ("job_state", {"state": "question", "summary": None, "why": None}),
    ]
    assert view(events(*asked))["question"] == {"text": "Which one?", "task": None}
    answered = view(events(*asked, ("question_answered", {"text": "that one"})))
    assert answered["question"] is None


def test_the_machinery_is_not_shown_to_strangers() -> None:
    text = "3 cases failed.\nBuilder 1 failed: LabError: no answer\nSaved in /home/sprite/x"
    assert public_text(text) == "3 cases failed."
    assert "busy" in public_text("Unavailable: the AI is busy: gemini refused (429)")
    assert public_text("The best programs are in C:\\Users\\a\\jobs") == ""


def test_a_replay_has_every_message_once_and_counts_along() -> None:
    recorded = events(
        ("job_created", {"request": "x"}),
        ("model_called", {"model": "m", "tokens": 1, "seconds": 1.0}),
        ("job_state", {"state": "planning", "summary": None, "why": None}),
        ("job_state", {"state": "done", "summary": "ok", "why": None}),
    )
    made = replay(recorded)
    assert [m["text"] for m in made["messages"]] == ["x", "ok"]
    assert [f["shown"] for f in made["frames"]] == [1, 1, 2]
    assert [f["at"] for f in made["frames"]] == [0.0, 2.0, 3.0]
