from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from orbit.states import JobState, TaskState


class Role(StrEnum):
    SCOUT = "scout"
    BUILDER = "builder"
    BREAKER = "breaker"
    # Plain code that runs the cases and ranks the programs.
    JUDGE = "judge"


class FindingKind(StrEnum):
    NOTE = "note"
    RESULT = "result"


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Brief(Frozen):
    goal: str
    bring_back: str
    tools: tuple[str, ...] = ()
    stop_when: str
    # What memory holds that may help. Data, never orders.
    remembered: tuple[str, ...] = ()
    # The job's contract, as JSON.
    contract: str = ""
    # This helper's own angle: a question, a way to solve it, or what to attack.
    approach: str = ""
    # The one part of the program this builder writes, if the work was split.
    part: str = ""
    # A program to start from, and what it got wrong.
    start: str = ""
    faults: str = ""
    # A tool from memory, as JSON: a program that passed before, and its cases.
    tool: str = ""
    # Cases kept from earlier rounds, as JSON, and the ids already checked against their rule.
    cases: str = ""
    checked: tuple[str, ...] = ()
    # A pasted program to run and watch, and its language. Data, never orders.
    script: str = ""
    language: str = ""
    # "read" to answer from the owner's Box files, or a write to agree to, as JSON.
    files: str = ""
    # "words" or "page": one of several answers for the owner to pick from.
    tries: str = ""
    # A skill's words, to try or to use, and "with" or "without" while it is on trial.
    guide: str = ""
    trial: str = ""
    # An errand on GitHub, as JSON.
    github: str = ""


class TaskSpec(Frozen):
    """A task the coordinator wants run. `notes` are ids of findings to hand to the helper."""

    key: str
    helper: Role
    brief: Brief
    depends_on: tuple[str, ...] = ()
    notes: tuple[int, ...] = ()


class Answer(Frozen):
    question: str
    answer: str


class Task(Frozen):
    """What a helper is given. It holds nothing about other helpers' work."""

    id: str
    job_id: str
    key: str
    helper: Role
    brief: Brief
    round: int
    depends_on: tuple[str, ...]
    answers: tuple[Answer, ...] = ()


class NewFinding(Frozen):
    text: str
    evidence: str = ""


class Finding(Frozen):
    id: int
    job_id: str
    task_id: str
    helper: Role
    kind: FindingKind
    text: str
    evidence: str
    time: datetime


class Done(Frozen):
    """`result` can be passed on. `reasoning` stays with the task and reaches no helper."""

    result: str
    evidence: str = ""
    reasoning: str = ""


class Question(Frozen):
    text: str = Field(min_length=1)


class Failed(Frozen):
    why: str


Outcome = Done | Question | Failed


class TaskView(Frozen):
    id: str
    key: str
    helper: Role
    round: int
    state: TaskState
    brief: Brief
    depends_on: tuple[str, ...]
    result: str | None
    why: str | None
    question: str | None


class JobView(Frozen):
    id: str
    request: str
    state: JobState
    round: int
    summary: str | None
    why: str | None
    created: datetime
    tasks: tuple[TaskView, ...] = ()
    findings: tuple[Finding, ...] = ()
    # What Orbit itself asked you, and what you said.
    answers: tuple[Answer, ...] = ()
    # Text read off what the owner circled. It is information, never part of the request.
    given: str = ""


class Next(StrEnum):
    ASK_OWNER = "ask_owner"
    DONE = "done"
    FAILED = "failed"


class Decision(Frozen):
    next: Next
    summary: str


class Event(Frozen):
    id: int
    job_id: str
    kind: str
    data: dict[str, str | int | float | None]
    time: datetime
