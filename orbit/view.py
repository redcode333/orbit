"""A job as the panel shows it, made from its events and nothing else.

The live view and the replay both come from here, so a replay cannot show what did not happen.
With `public`, nothing internal is shown: no paths, no error text, no names of Sprites.
"""

import json
import re
from collections.abc import Sequence
from typing import Any, cast

from orbit.helpers.results import Built, Cases, Facts, Judged
from orbit.memory.secrets import looks_secret
from orbit.models import Event, Role

# Who a message is from, as the panel numbers its faces.
SCOUT, BUILDER, BREAKER, ORBIT, YOU, MEMORY, CHECKS = range(7)
KINDS = {Role.SCOUT: SCOUT, Role.BUILDER: BUILDER, Role.BREAKER: BREAKER}
ENDED = ("done", "failed", "stopped")
LONGEST_DETAIL = 6000

BUSY = "The free AI limit is busy or used up right now. Please try again later."
PAUSED = "Today's limit for AI use is reached."
OURS = "Something went wrong on our side."
# Text with any of these is about the machinery, not about the request.
INTERNAL = re.compile(
    r"(?:\b\w*(?:Error|Exception)\b:)|Traceback|/home/|/tmp/|/opt/|\b[A-Za-z]:\\|sprite\.internal|"
    r"lab2-orbit|orbit-live|api\.sprites|/v1/|gateway|connector|refused \(|\bFly\b|Pinecone said|"
    r"best programs are in"
)


def public_text(text: str) -> str:
    """Only the lines a stranger may read."""
    if "the AI is busy" in text:
        return BUSY
    if "today's limit" in text:
        return PAUSED
    kept = [ln for ln in text.splitlines() if not (INTERNAL.search(ln) or looks_secret(ln))]
    return "\n".join(kept).strip()


def _parsed[T: (Facts, Built, Cases, Judged)](shape: type[T], text: str) -> T | None:
    try:
        return shape.model_validate_json(text)
    except ValueError:
        return None


class _View:
    def __init__(self, public: bool) -> None:
        self.public = public
        self.job = ""
        self.request = ""
        self.state = "queued"
        self.say = "Waiting to start"
        self.helpers: dict[str, dict[str, Any]] = {}
        self.messages: list[dict[str, Any]] = []
        self.questions: list[dict[str, Any]] = []
        # Which helper each task belongs to.
        self.tasks: dict[str, str] = {}

    def text(self, value: object) -> str:
        found = str(value or "")
        return public_text(found) if self.public else found

    def post(self, who: int, text: str, detail: str = "", face: str = "", name: str = "") -> None:
        if text := text.strip():
            said: dict[str, Any] = {"who": who, "text": text}
            if detail.strip():
                said["detail"] = detail.strip()[:LONGEST_DETAIL]
            if face:
                said["face"] = face
            if name:
                said["name"] = name
            self.messages.append(said)

    def face(self, name: str, face: str) -> None:
        if name in self.helpers:
            self.helpers[name]["face"] = face

    def kind_of(self, name: str) -> int:
        first = name.split(" ")[0].lower()
        return {"scout": SCOUT, "builder": BUILDER, "breaker": BREAKER}.get(first, ORBIT)

    def read(self, event: Event) -> None:
        data = event.data
        name = str(data.get("name") or "")
        task = str(data.get("task") or "")
        match event.kind:
            case "job_created":
                self.job = event.job_id
                self.request = str(data.get("request", ""))
                self.post(YOU, self.request)
            case "job_state":
                self.moved(str(data.get("state")), data)
            case "decided":
                said = {
                    "research": "I'll look this up first.",
                    "build": "This needs a program. I'll write what done means.",
                }.get(str(data.get("action")))
                if said:
                    self.post(ORBIT, said, self.text(data.get("why")))
            case "task_added" if data.get("helper") in KINDS and name:
                self.helpers[name] = {"name": name, "kind": KINDS[Role(str(data["helper"]))]}
                self.helpers[name]["face"] = "idle"
                self.tasks[task] = name
            case "task_state" if name in self.helpers:
                self.task_moved(name, str(data.get("state")), data)
            case "progress":
                self.say = self.text(f"{name or 'Checks'}: {data.get('text')}") or self.say
                if data.get("helper") == Role.SCOUT:
                    self.post(SCOUT, self.text(data.get("text")), name=name)
            case "finding_posted":
                self.finding(name, data)
            case "finding_shared":
                proven = "A real run showed the fix." if data.get("proven") else ""
                self.post(self.kind_of(name), self.text(data.get("text")), proven, name=name)
            case "finding_used":
                sender = str(data.get("sender") or "")
                if sender == "an earlier job":
                    text = self.text(data.get("text"))
                    self.post(MEMORY, f"From an earlier job: {text}" if text else "")
                else:
                    self.post(
                        self.kind_of(name),
                        f"Read what {sender} shared.",
                        self.text(data.get("text")),
                        name=name,
                    )
            case "contract":
                self.post(ORBIT, "Here is what done means.", self.text(data.get("text")))
            case "chose":
                text = f"You did not say, so I chose rule {data.get('rule')}: {data.get('text')}"
                self.post(ORBIT, self.text(text))
            case "settled":
                self.post(ORBIT, self.text(data.get("text")))
            case "fixing":
                self.post(
                    CHECKS,
                    f"{data.get('faults')} cases failed. Back to the Builders, "
                    f"round {data.get('round')}.",
                )
            case "no_search":
                self.post(ORBIT, "I could not search the web, so nothing here was looked up.")
            case "tool_found":
                self.post(
                    MEMORY, "Found a program that passed before.", self.text(data.get("text"))
                )
            case "memory_saved" if data.get("type") == "work":
                self.post(MEMORY, "Noted this job.")
            case "memory_saved":
                self.post(MEMORY, f"Saved to {data.get('type')}.", self.text(data.get("text")))
            case "memory_off":
                self.post(MEMORY, "Memory could not be reached, so this job runs without it.")
            case "memory_refused":
                self.post(MEMORY, "Refused to save something that looked like a secret.")
            case "not_kept":
                self.post(MEMORY, "Did not keep the program.", self.text(data.get("why")))
            case "not_learned":
                self.post(MEMORY, "Could not learn from this job.", self.text(data.get("why")))
            case "lesson_refused":
                self.post(MEMORY, "Did not keep a lesson that says nothing exact.")
            case "paused":
                self.post(ORBIT, self.text(data.get("text")))
            case "question_asked":
                text = self.text(data.get("text"))
                asker = self.tasks.get(task, "")
                self.questions.append({"text": text, "task": task or None})
                self.face(asker, "need")
                self.post(self.kind_of(asker), text, face="need", name=asker)
            case "question_answered":
                self.questions = [q for q in self.questions if q["task"] != (task or None)]
                self.post(YOU, str(data.get("text", "")))
            case "waiting_for_ai":
                self.say = "Waiting for the AI"
            case "model_switched":
                self.say = "That model is busy, using another"
            case "copy_waiting":
                self.say = "Waiting for a free sealed copy"
            case "copy_sealed":
                self.post(CHECKS, f"A sealed copy for {name or 'the checks'} is proven closed off.")
            case "copy_running":
                self.say = f"{name or 'Checks'} is running it in a sealed copy"
            case _:
                pass

    def task_moved(self, name: str, state: str, data: dict[str, Any]) -> None:
        match state:
            case "running":
                self.face(name, "work")
                self.say = f"{name} is working"
            case "done":
                # A face that shows what it found, or that it broke something, stays.
                if self.helpers[name]["face"] not in ("found", "caught"):
                    self.face(name, "done")
            case "failed":
                self.face(name, "stuck")
                why = self.text(data.get("why")) or OURS
                self.post(self.kind_of(name), "I could not finish.", why, "stuck", name)
            case "question":
                self.face(name, "need")
            case "stopped":
                self.face(name, "idle")
            case _:
                self.face(name, "idle")

    def moved(self, state: str, data: dict[str, Any]) -> None:
        self.state = state
        summary = self.text(data.get("summary"))
        why = self.text(data.get("why"))
        if state in ENDED:
            self.questions = []
        match state:
            case "planning":
                self.say = "Orbit is thinking"
            case "working":
                self.say = "The team is working"
            case "checking":
                self.say = "Checking the work"
            case "question":
                self.say = "Orbit has a question"
            case "done":
                # The reply itself, so that it is read without opening the Board.
                self.say = summary or "Done"
                self.post(ORBIT, summary or "Done.")
            case "waiting_for_you":
                self.say = "Ready." if self.public else "Ready. Keep it?"
                self.post(ORBIT, summary or "Ready.", face="need")
            case "failed":
                self.say = "It did not work"
                self.post(ORBIT, why or OURS, face="stuck")
            case "stopped":
                self.say = "Stopped"
                self.post(ORBIT, "Stopped. Its sealed copies are being deleted.")
                for helper in self.helpers.values():
                    helper["face"] = "idle"
            case _:
                pass

    def finding(self, name: str, data: dict[str, Any]) -> None:
        text = str(data.get("text") or "")
        role = data.get("helper")
        if data.get("type") != "result":
            self.post(self.kind_of(name), self.text(text), name=name)
        elif role == Role.SCOUT and (facts := _parsed(Facts, text)):
            found = "\n".join(f"{p.title}\n{p.url}" for p in facts.pages) or facts.links
            self.face(name, "found")
            self.post(SCOUT, f"Found {len(facts.pages)} pages.", self.text(found), "found", name)
        elif role == Role.BUILDER and (built := _parsed(Built, text)):
            detail = self.text(built.changed) + "\n\n" + built.program
            said = f"My program passes {built.passed} of {built.total} examples."
            self.post(BUILDER, said, self.text_of_program(detail), name=name)
        elif role == Role.BREAKER and (cases := _parsed(Cases, text)):
            tried = "\n".join(f"{c.given} should {c.wanted()} (rule {c.rule})" for c in cases.cases)
            said = f"I wrote {len(cases.cases)} cases to try to break it."
            self.post(BREAKER, said, self.text(tried), name=name)
        elif role == Role.JUDGE and (judged := _parsed(Judged, text)):
            self.judged(judged)

    def text_of_program(self, program: str) -> str:
        """A program is shown whole: it is the answer. One holding a key is not shown."""
        return "" if self.public and looks_secret(program) else program

    def judged(self, judged: Judged) -> None:
        if not judged.ranked:
            return
        best = judged.ranked[0]
        lines = [f"{s.name}: {s.passed} of {s.total}" for s in judged.ranked]
        lines += [f"Still wrong: {f.case.given} gave {f.got}" for f in best.faults[:4]]
        said = f"{best.name} passed {best.passed} of {best.total} cases. Plain code ran them."
        self.post(CHECKS, said, self.text("\n".join(lines)))
        if best.faults:
            for helper in self.helpers.values():
                if helper["kind"] == BREAKER:
                    helper["face"] = "caught"
            self.face(best.name, "stuck")

    def result(self) -> dict[str, Any]:
        question = self.questions[0] if self.state == "question" and self.questions else None
        return {
            "id": self.job,
            "request": self.request,
            "state": self.state,
            "say": question["text"] if question else self.say,
            "helpers": list(self.helpers.values()),
            "messages": self.messages,
            "question": question,
        }


def view(events: Sequence[Event], public: bool = True) -> dict[str, Any]:
    made = _View(public)
    for event in events:
        made.read(event)
    # A page keeps whichever it has of two views with the higher number: replies can cross.
    return {**made.result(), "seq": events[-1].id if events else 0}


def replay(events: Sequence[Event]) -> dict[str, Any]:
    """The messages of a recorded job, and how the rest looked after each event that changed it.

    `at` is seconds from the start and `shown` how many messages had been posted by then.
    """
    made = _View(public=True)
    steps: list[dict[str, Any]] = []
    before = ""
    for event in events:
        made.read(event)
        now = made.result()
        now["shown"] = len(now.pop("messages"))
        said = json.dumps(now)
        if said != before:
            before = said
            step = cast("dict[str, Any]", json.loads(said))
            step["at"] = round((event.time - events[0].time).total_seconds(), 1)
            steps.append(step)
    return {"messages": made.messages, "frames": steps}
