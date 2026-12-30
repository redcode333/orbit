from enum import StrEnum


class JobState(StrEnum):
    QUEUED = "queued"
    PLANNING = "planning"
    WORKING = "working"
    CHECKING = "checking"
    QUESTION = "question"
    WAITING_FOR_YOU = "waiting_for_you"
    DONE = "done"
    FAILED = "failed"
    STOPPED = "stopped"


class TaskState(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    QUESTION = "question"
    DONE = "done"
    FAILED = "failed"
    STOPPED = "stopped"


J = JobState
T = TaskState

JOB_MOVES: dict[JobState, frozenset[JobState]] = {
    J.QUEUED: frozenset({J.PLANNING, J.FAILED, J.STOPPED}),
    J.PLANNING: frozenset({J.WORKING, J.CHECKING, J.QUESTION, J.FAILED, J.STOPPED}),
    J.WORKING: frozenset({J.CHECKING, J.QUESTION, J.FAILED, J.STOPPED}),
    J.CHECKING: frozenset({J.WORKING, J.QUESTION, J.WAITING_FOR_YOU, J.DONE, J.FAILED, J.STOPPED}),
    J.QUESTION: frozenset({J.PLANNING, J.WORKING, J.CHECKING, J.FAILED, J.STOPPED}),
    J.WAITING_FOR_YOU: frozenset({J.DONE, J.STOPPED}),
    J.DONE: frozenset(),
    J.FAILED: frozenset(),
    J.STOPPED: frozenset(),
}

TASK_MOVES: dict[TaskState, frozenset[TaskState]] = {
    T.PENDING: frozenset({T.RUNNING, T.FAILED, T.STOPPED}),
    T.RUNNING: frozenset({T.DONE, T.FAILED, T.QUESTION, T.STOPPED}),
    T.QUESTION: frozenset({T.PENDING, T.FAILED, T.STOPPED}),
    T.DONE: frozenset(),
    T.FAILED: frozenset(),
    T.STOPPED: frozenset(),
}

FINISHED_JOBS = frozenset(state for state, moves in JOB_MOVES.items() if not moves)
FINISHED_TASKS = frozenset(state for state, moves in TASK_MOVES.items() if not moves)


class BadMove(Exception):
    def __init__(self, what: str, old: str, new: str) -> None:
        super().__init__(f"a {what} cannot move from {old} to {new}")


def check_job_move(old: JobState, new: JobState) -> None:
    if new not in JOB_MOVES[old]:
        raise BadMove("job", old, new)


def check_task_move(old: TaskState, new: TaskState) -> None:
    if new not in TASK_MOVES[old]:
        raise BadMove("task", old, new)
