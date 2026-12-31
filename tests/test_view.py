"""The panel shows what the events say and nothing they do not."""

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta

from orbit.helpers.results import Built, Judged, Scored
from orbit.models import Event
from orbit.view import replay, view
from orbit.wording import BUSY, public_text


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


def _ranked(passed: int, total: int, answer: str = "") -> str:
    best = Scored(name="Builder 1", program="p", passed=passed, total=total, seconds=0.1)
    judged = Judged(ranked=(best,), cases=(), checked=(), dropped=0, answer=answer)
    return judged.model_dump_json()


def _ended(judged: str, state: str, said: str) -> list[Event]:
    return events(
        ("job_created", {"request": "x"}),
        ("finding_posted", {"helper": "judge", "type": "result", "text": judged}),
        ("job_state", {"state": state, "summary": said, "why": said}),
    )


def test_the_answer_comes_first_and_the_working_is_behind_details() -> None:
    summary = (
        "For your numbers:\n  each share: 22.50\n(I used total_bill 90, people (a_b).)\n"
        "Not checked: 5 is not in your request.\nBuilder 1 passed 7 of 7 cases: f(total_bill).\n"
        "I chose: raise ValueError."
    )
    found = view(_ended(_ranked(7, 7, '{"value": {"each_share": 22.5}}'), "done", summary))
    assert found["say"] == (
        "each share: 22.50\nChecked: it passed 7 of 7 tests.\n"
        "Not checked: 5 is not in your request."
    )
    last = found["messages"][-1]
    assert last["text"] == found["say"]
    assert "total_bill" in last["detail"] and "I chose" not in last["detail"]


def test_a_failure_is_said_without_code_words() -> None:
    refused = "The program refused your numbers (total_bill 1): ValueError: no."
    for judged, why, wanted in (
        (_ranked(5, 7), "Still wrong: {'a_b': 1} gave ValueError", "passed 5 of 7 tests"),
        (_ranked(7, 7), refused, "would not accept your numbers"),
    ):
        for public in (True, False):
            said = view(_ended(judged, "failed", why), public=public)["say"]
            assert wanted in said and "ValueError" not in said and "_" not in said
    busy = "Builder 1 failed: Unavailable: the AI is busy: m refused (429)"
    owner = view(events(("job_state", {"state": "failed", "why": busy})), public=False)
    assert owner["say"] == BUSY and owner["messages"][-1]["detail"] == busy


def test_rules_are_listed_once_and_a_busy_model_is_not_the_status() -> None:
    found = view(
        events(
            ("job_created", {"request": "x"}),
            ("job_state", {"state": "working"}),
            ("chose", {"rule": 1, "text": "Halves round up."}),
            ("chose", {"rule": 2, "text": "raise ValueError when empty."}),
            ("model_switched", {"model": "b", "instead_of": "a"}),
            ("waiting_for_ai", {"model": "b", "seconds": 3.0}),
            ("not_kept", {"why": "the program has 1e-09 written into it, not passed in"}),
        )
    )
    assert found["say"] == "The team is working"
    rules, kept = found["messages"][1:]
    assert rules["text"] == "You left some things open, so I chose 2 rules."
    assert rules["detail"].count("Halves round up.") == 1
    assert "1e-09" not in kept["text"] and "fixed number" in kept["text"]
