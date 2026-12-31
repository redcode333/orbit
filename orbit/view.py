"""A job as the panel shows it, made from its events and nothing else.

The live view and the replay both come from here, so a replay cannot show what did not happen.
With `public`, nothing internal is shown: no paths, no error text, no names of Sprites.
"""

import json
from collections.abc import Sequence
from typing import Any, cast

from orbit.helpers.files import Answered
from orbit.helpers.repos import Shelf
from orbit.helpers.results import Built, Cases, Facts, Judged
from orbit.memory.secrets import looks_secret
from orbit.models import Event, Role
from orbit.skills import CHOOSE, KEEP
from orbit.tries import PICK, Tried
from orbit.wording import OURS, answered, failed, public_text

# Who a message is from, as the panel numbers its faces.
SCOUT, BUILDER, BREAKER, ORBIT, YOU, MEMORY, CHECKS = range(7)
KINDS = {Role.SCOUT: SCOUT, Role.BUILDER: BUILDER, Role.BREAKER: BREAKER}
ENDED = ("done", "failed", "stopped")
LONGEST_DETAIL = 6000
SAVED = {
    "work": "Noted this job.",
    "likes": "Remembered your answer.",
    "lessons": "Remembered a lesson.",
    "tools": "Kept the program for next time.",
}


def _parsed[T: (Facts, Built, Cases, Judged, Answered, Tried, Shelf)](
    shape: type[T], text: str
) -> T | None:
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
        # The last ranking, which holds the answer itself.
        self.ranking: Judged | None = None
        self.watched = ""
        self.mail: dict[str, str] | None = None
        # The newest set of answers to pick from.
        self.tries: list[dict[str, str]] = []
        # The rules Orbit chose, gathered into one message.
        self.rules: list[str] = []
        self.rules_message: dict[str, Any] = {}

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
                if data.get("helper") == Role.BUILDER:
                    self.tries = []  # a new round of them replaces the last
                self.helpers[name] = {"name": name, "kind": KINDS[Role(str(data["helper"]))]}
                self.helpers[name]["face"] = "idle"
                self.tasks[task] = name
            case "task_state" if name in self.helpers:
                self.task_moved(name, str(data.get("state")), data)
            case "progress":
                # What it reports can hold raw values, so the status only says who is busy.
                self.say = f"{name} is working" if name in self.helpers else "Checking the work"
                if data.get("helper") == Role.SCOUT:
                    self.post(SCOUT, self.text(data.get("text")), name=name)
            case "finding_posted":
                self.finding(name, data)
            case "finding_shared":
                proven = bool(data.get("proven"))
                said = "Fixed a mistake and shared it." if proven else "Found something to fix."
                detail = self.text(data.get("text"))
                self.post(self.kind_of(name), said, detail, name=name)
            case "finding_used":
                sender = str(data.get("sender") or "")
                if sender == "an earlier job":
                    if text := self.text(data.get("text")):
                        self.post(MEMORY, "Using something learned in an earlier job.", text)
                else:
                    self.post(
                        self.kind_of(name),
                        f"Read what {sender} shared.",
                        self.text(data.get("text")),
                        name=name,
                    )
            case "written":
                self.say = self.text(data.get("text"))
                self.post(ORBIT, self.say)
            case "contract":
                self.post(ORBIT, "Here is what done means.", self.text(data.get("text")))
            case "chose":
                self.chose(f"{data.get('rule')}. {data.get('text')}")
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
            case "memory_saved":
                kind = str(data.get("type"))
                detail = "" if kind == "work" else self.text(data.get("text"))
                self.post(MEMORY, SAVED.get(kind, "Remembered this."), detail)
            case "memory_off":
                self.post(MEMORY, "Memory could not be reached, so this job runs without it.")
            case "memory_refused":
                self.post(MEMORY, "I did not save that, because it looked like a secret.")
            case "not_kept":
                # Only one thing refuses a program: a number written into it.
                said = "I did not keep this program for next time. It has a fixed number in it,"
                self.post(MEMORY, f"{said} so it may not fit another request.", self.why(data))
            case "not_learned":
                self.post(MEMORY, "I could not save what I learned from this job.", self.why(data))
            case "lesson_refused":
                self.post(MEMORY, "I did not keep a lesson, because it named no exact case.")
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
            case "copy_waiting":
                self.say = "Waiting for a free sealed copy"
            case "copy_sealed":
                self.post(CHECKS, f"A sealed copy for {name or 'the checks'} is proven closed off.")
            case "copy_running":
                self.say = f"{name or 'Checks'} is running it in a sealed copy"
            case _:
                pass

    def why(self, data: dict[str, Any]) -> str:
        return self.text(data.get("why"))

    def chose(self, rule: str) -> None:
        self.rules.append(rule)
        count = len(self.rules)
        said = f"You left some things open, so I chose {count} {'rule' if count == 1 else 'rules'}."
        if not self.rules_message:
            self.rules_message = {"who": ORBIT}
            self.messages.append(self.rules_message)
        self.rules_message["text"] = said
        if detail := self.text("\n".join(self.rules)):
            self.rules_message["detail"] = detail[:LONGEST_DETAIL]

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
                said, detail = answered(str(data.get("summary") or ""), self.ranking)
                said = said if said == self.watched else self.text(said)
                # The answer itself, so that it is read without opening the Board.
                self.say = said or "Done"
                self.post(ORBIT, said or "Done.", self.text(detail))
            case "waiting_for_you":
                said, detail = answered(str(data.get("summary") or ""), self.ranking)
                # What would be written is read where the Yes button is.
                self.say = "Ready." if self.public else said or "Waiting for your Yes or No."
                self.post(ORBIT, self.text(said) or "Ready.", self.text(detail), face="need")
            case "failed":
                said, detail = failed(str(data.get("why") or ""), self.ranking)
                self.say = self.text(said) or OURS
                self.post(ORBIT, self.say, self.text(detail), face="stuck")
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
            self.post(self.kind_of(name), "Left a note.", self.text(text), name=name)
        elif role == Role.SCOUT and (facts := _parsed(Facts, text)):
            found = "\n".join(f"{p.title}\n{p.url}" for p in facts.pages) or facts.links
            self.face(name, "found")
            self.post(SCOUT, f"Found {len(facts.pages)} pages.", self.text(found), "found", name)
        elif role == Role.BUILDER and (tried := _parsed(Tried, text)):
            body = self.text_of_program(tried.body)
            made = {"title": self.text(tried.title), "body": body, "kind": tried.kind}
            if not tried.trial:
                made |= {"button": "Keep this one", "reply": tried.name}
            else:
                made["title"] = f"{'With' if tried.trial == 'with' else 'Without'} the skill"
                if tried.trial == "with":
                    made |= {"button": "Keep this skill", "reply": "keep"}
            # In the order of the Builders, whichever finished first.
            self.tries.append(made | {"by": tried.name})
            self.tries.sort(key=lambda one: one.get("by", ""))
            self.post(BUILDER, f"My try: {made['title']}.", name=name)
        elif role == Role.BUILDER and (built := _parsed(Built, text)):
            detail = self.text(built.changed) + "\n\n" + built.program
            said = f"My program passes {built.passed} of {built.total} examples."
            self.post(BUILDER, said, self.text_of_program(detail), name=name)
        elif role == Role.BREAKER and (cases := _parsed(Cases, text)):
            tried = "\n".join(f"{c.given} should {c.wanted()} (rule {c.rule})" for c in cases.cases)
            said = f"I wrote {len(cases.cases)} cases to try to break it."
            self.post(BREAKER, said, self.text(tried), name=name)
        elif role == Role.SCOUT and not self.public and (shelf := _parsed(Shelf, text)):
            self.tries = [
                {
                    "title": skill.title,
                    "body": f"{skill.why or skill.about}\n\n{skill.checked}\n\n{skill.repo}\n"
                    f"{skill.stars} stars, licence: {skill.licence}\n{skill.url}",
                    "kind": "words",
                    "button": "Try this one",
                    "reply": skill.repo,
                }
                for skill in shelf.skills
            ]
            self.post(SCOUT, f"Found {len(shelf.skills)} skills.", name=name)
        elif role == Role.JUDGE and (judged := _parsed(Judged, text)):
            self.judged(judged)
        elif role == Role.SCOUT and not self.public and (files := _parsed(Answered, text)):
            if files.mail:
                self.mail = files.mail.model_dump()
                self.post(
                    ORBIT,
                    "I drafted a mail. Press Open in my mail app, attach the file yourself and "
                    "send it. I never send mail.",
                )
        elif role == Role.JUDGE:
            # What the watcher saw a pasted program try. Its names are the program's own, so no
            # line of it is left out: that would hide what it did.
            self.watched = text

    def text_of_program(self, program: str) -> str:
        """A program is shown whole: it is the answer. One holding a key is not shown."""
        return "" if self.public and looks_secret(program) else program

    def judged(self, judged: Judged) -> None:
        if not judged.ranked:
            return
        self.ranking = judged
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
            "mail": self.mail,
            "tries": self.tries,
            "picking": bool(question and question["text"] in (PICK, CHOOSE, KEEP)),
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
