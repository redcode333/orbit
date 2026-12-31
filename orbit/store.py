"""Every read and write of jobs, tasks, findings and events."""

import json
import secrets
from collections.abc import Sequence
from typing import Any

from pydantic import TypeAdapter

from orbit.db import Change, Database, now
from orbit.graph import BadPlan, check_plan
from orbit.models import (
    Answer,
    Brief,
    Done,
    Event,
    Failed,
    Finding,
    FindingKind,
    Frozen,
    JobView,
    NewFinding,
    Outcome,
    Question,
    Role,
    Task,
    TaskSpec,
    TaskView,
)
from orbit.states import (
    FINISHED_JOBS,
    FINISHED_TASKS,
    JobState,
    TaskState,
    check_job_move,
    check_task_move,
)

ANSWERS = TypeAdapter(tuple[Answer, ...])


def name_of(key: str) -> str:
    """'builder-3-r2' is Builder 3. A key with no number has no name of its own."""
    kind, _, number = key.partition("-")
    return f"{kind.title()} {number.split('-')[0]}" if number[:1].isdigit() else ""


class UnknownJob(Exception):
    pass


class NotWaiting(Exception):
    """There is no question that this answer could belong to."""


class Receipt(Frozen):
    finding_id: int
    task_id: str
    helper: Role
    time: str


class Store:
    def __init__(self, db: Database) -> None:
        self.db = db

    # Reading

    def state(self, job_id: str) -> JobState:
        row = self.db.one("select state from jobs where id=?", job_id)
        if row is None:
            raise UnknownJob(job_id)
        return JobState(row["state"])

    def job(self, job_id: str) -> JobView:
        row = self.db.one("select * from jobs where id=?", job_id)
        if row is None:
            raise UnknownJob(job_id)
        tasks = tuple(self._view(task) for task in self._task_rows(job_id))
        answered = self.db.all(
            "select question, answer from asked where job_id=? and answer is not null order by id",
            job_id,
        )
        given = self.db.one("select text from given where job_id=?", job_id)
        return JobView.model_validate(
            {
                **dict(row),
                "given": given["text"] if given else "",
                "tasks": tasks,
                "findings": self.findings(job_id),
                "answers": [dict(a) for a in answered],
            }
        )

    def add_talk(self, words: str, answer: str) -> None:
        with self.db.change() as change:
            change.execute(
                "insert into talks(words, answer, time) values(?,?,?)", words, answer, now()
            )

    def chats(self, most: int = 40) -> list[dict[str, str]]:
        """The owner's newest requests and what came of each, oldest first."""
        jobs = self.db.all(
            "select id, request, coalesce(summary, why, '') as answer, created as time from jobs"
            " where id not in (select job_id from visits) order by created desc limit ?",
            most,
        )
        talks = self.db.all(
            "select '' as id, words as request, answer, time from talks order by id desc limit ?",
            most,
        )
        found = sorted((dict(r) for r in (*jobs, *talks)), key=lambda r: str(r["time"]))
        return [{k: str(v)[:600] for k, v in r.items()} for r in found[-most:]]

    def jobs(self) -> list[JobView]:
        rows = self.db.all("select * from jobs order by created desc, rowid desc")
        return [JobView.model_validate(dict(row)) for row in rows]

    def findings(self, job_id: str) -> tuple[Finding, ...]:
        rows = self.db.all("select * from findings where job_id=? order by id", job_id)
        return tuple(Finding.model_validate(dict(row)) for row in rows)

    def receipts(self, job_id: str) -> list[Receipt]:
        rows = self.db.all(
            "select finding_id, task_id, helper, time from receipts where job_id=?"
            " order by time, finding_id",
            job_id,
        )
        return [Receipt.model_validate(dict(row)) for row in rows]

    def events(self, after: int = 0, limit: int = -1) -> list[Event]:
        rows = self.db.all("select * from events where id>? order by id limit ?", after, limit)
        return [Event.model_validate({**dict(r), "data": json.loads(r["data"])}) for r in rows]

    def last_event(self) -> int:
        return int(self.db.one("select coalesce(max(id), 0) as last from events")["last"])

    def tasks(self, job_id: str) -> list[TaskView]:
        return [self._view(row) for row in self._task_rows(job_id)]

    def steps(self, task_id: str) -> int:
        return int(self._task_row(task_id)["steps"])

    # Visitors. A job with no visit recorded is the owner's.

    def whose(self, job_id: str) -> str:
        self.state(job_id)
        row = self.db.one("select who from visits where job_id=?", job_id)
        return str(row["who"]) if row else ""

    def jobs_of(self, visitor: str) -> list[JobView]:
        rows = self.db.all(
            "select jobs.* from jobs left join visits on visits.job_id=jobs.id"
            " where coalesce(visits.who, '')=? order by created desc, jobs.rowid desc",
            visitor,
        )
        return [JobView.model_validate(dict(row)) for row in rows]

    def visits_today(self, visitor: str = "", origin: str = "") -> int:
        """Visitor jobs started this UTC day: by one visitor, from one address, or by everyone."""
        row = self.db.one(
            "select count(*) as total from visits where time>=?"
            " and (?='' or who=?) and (?='' or origin=?)",
            now()[:10],
            visitor,
            visitor,
            origin,
            origin,
        )
        return int(row["total"])

    def job_events(self, job_id: str) -> list[Event]:
        rows = self.db.all("select * from events where job_id=? order by id", job_id)
        return [Event.model_validate({**dict(r), "data": json.loads(r["data"])}) for r in rows]

    # Jobs

    def create_job(self, request: str, visitor: str = "", origin: str = "", given: str = "") -> str:
        job_id = secrets.token_hex(8)
        with self.db.change() as change:
            change.execute(
                "insert into jobs(id, request, state, round, created) values(?,?,?,0,?)",
                job_id,
                request,
                JobState.QUEUED,
                now(),
            )
            change.event(job_id, "job_created", request=request)
            if given:
                change.execute("insert into given values(?,?)", job_id, given)
            if visitor:
                change.execute("insert into visits values(?,?,?,?)", job_id, visitor, origin, now())
        return job_id

    def move_job(
        self, job_id: str, new: JobState, summary: str | None = None, why: str | None = None
    ) -> None:
        with self.db.change() as change:
            self._move_job(change, job_id, new, summary, why)

    def end_job(self, job_id: str, new: JobState, why: str) -> bool:
        """Fail or stop a job and every unfinished task in it. False if it was already over."""
        if self.state(job_id) in FINISHED_JOBS:
            return False
        with self.db.change() as change:
            for row in self._task_rows(job_id):
                if TaskState(row["state"]) not in FINISHED_TASKS:
                    self._move_task(change, row, TaskState.STOPPED)
            self._move_job(change, job_id, new, why=why)
        return True

    def recover(self) -> None:
        """A job that was waiting for the owner needs no helpers, so it survives a restart."""
        for job in self.jobs():
            if job.state not in FINISHED_JOBS and job.state != JobState.WAITING_FOR_YOU:
                self.end_job(job.id, JobState.STOPPED, "Orbit restarted")

    # Tasks

    def add_tasks(self, job_id: str, specs: Sequence[TaskSpec]) -> None:
        """Start the next round. Nothing is saved if any part of the plan is wrong."""
        with self.db.change() as change:
            self._move_job(change, job_id, JobState.WORKING)
            check_plan(specs, {row["key"] for row in self._task_rows(job_id)})
            change.execute("update jobs set round=round+1 where id=?", job_id)
            number = self.db.one("select round from jobs where id=?", job_id)["round"]
            for spec in specs:
                self._check_notes(job_id, spec)
                task_id = secrets.token_hex(8)
                change.execute(
                    "insert into tasks(id, job_id, key, helper, brief, round, depends_on, notes,"
                    " state) values(?,?,?,?,?,?,?,?,?)",
                    task_id,
                    job_id,
                    spec.key,
                    spec.helper,
                    spec.brief.model_dump_json(),
                    number,
                    json.dumps(spec.depends_on),
                    json.dumps(spec.notes),
                    TaskState.PENDING,
                )
                change.event(
                    job_id,
                    "task_added",
                    task=task_id,
                    helper=spec.helper,
                    key=spec.key,
                    name=name_of(spec.key),
                )

    def start_task(self, task_id: str) -> tuple[Task, list[Finding]]:
        """Mark it running and record which findings its helper is now being given."""
        with self.db.change() as change:
            row = self._task_row(task_id)
            self._move_task(change, row, TaskState.RUNNING)
            findings = {f.id: f for f in self.findings(row["job_id"])}
            notes = [findings[note] for note in json.loads(row["notes"])]
            keys = dict(
                change.execute("select id, key from tasks where job_id=?", row["job_id"]).fetchall()
            )
            for note in notes:
                added = change.execute(
                    "insert or ignore into receipts values(?,?,?,?,?)",
                    note.id,
                    task_id,
                    row["job_id"],
                    row["helper"],
                    now(),
                )
                if added.rowcount:
                    change.event(
                        row["job_id"],
                        "finding_passed",
                        task=task_id,
                        helper=row["helper"],
                        name=name_of(row["key"]) or row["helper"],
                        finding=note.id,
                        sender=name_of(keys[note.task_id]) or note.helper,
                        text=note.text,
                    )
        return self._task(row), notes

    def finish_task(self, task_id: str, outcome: Outcome) -> None:
        """A task that is already over, for example stopped, is left as it is."""
        with self.db.change() as change:
            row = self._task_row(task_id)
            if TaskState(row["state"]) in FINISHED_TASKS:
                return
            job_id = row["job_id"]
            match outcome:
                case Done():
                    change.execute(
                        "update tasks set result=?, reasoning=? where id=?",
                        outcome.result,
                        outcome.reasoning,
                        task_id,
                    )
                    finding = NewFinding(text=outcome.result, evidence=outcome.evidence)
                    self._add_finding(change, row, FindingKind.RESULT, finding)
                    self._move_task(change, row, TaskState.DONE)
                case Failed():
                    change.execute("update tasks set why=? where id=?", outcome.why, task_id)
                    self._move_task(change, row, TaskState.FAILED, why=outcome.why)
                case Question():
                    change.execute("update tasks set question=? where id=?", outcome.text, task_id)
                    self._move_task(change, row, TaskState.QUESTION)
                    change.event(job_id, "question_asked", task=task_id, text=outcome.text)
                    if self.state(job_id) == JobState.WORKING:
                        self._move_job(change, job_id, JobState.QUESTION)

    def ask_owner(self, job_id: str, question: str) -> None:
        """Orbit itself asks, before any helper could."""
        with self.db.change() as change:
            change.execute("insert into asked(job_id, question) values(?,?)", job_id, question)
            self._move_job(change, job_id, JobState.QUESTION)
            change.event(job_id, "question_asked", text=question)

    def answer(self, job_id: str, text: str, task_id: str | None = None) -> None:
        self.state(job_id)
        open_one = self.db.one("select id from asked where job_id=? and answer is null", job_id)
        if open_one and task_id is None and self.state(job_id) == JobState.QUESTION:
            with self.db.change() as change:
                change.execute("update asked set answer=? where id=?", text, open_one["id"])
                change.event(job_id, "question_answered", text=text)
            return
        asking = [r for r in self._task_rows(job_id) if r["state"] == TaskState.QUESTION]
        matching = [r for r in asking if task_id in (None, r["id"])]
        if len(matching) != 1:
            raise NotWaiting("name the task you are answering" if matching else "no open question")
        row = matching[0]
        answers = (*self._task(row).answers, Answer(question=row["question"], answer=text))
        with self.db.change() as change:
            change.execute(
                "update tasks set answers=?, question=null where id=?",
                ANSWERS.dump_json(answers).decode(),
                row["id"],
            )
            self._move_task(change, row, TaskState.PENDING)
            change.event(job_id, "question_answered", task=row["id"], text=text)
            if len(asking) == 1 and self.state(job_id) == JobState.QUESTION:
                self._move_job(change, job_id, JobState.WORKING)

    # What a running helper writes

    def progress(self, task_id: str, text: str) -> None:
        with self.db.change() as change:
            row = self._task_row(task_id)
            if row["state"] != TaskState.RUNNING:
                return
            change.execute("update tasks set steps=steps+1 where id=?", task_id)
            change.event(
                row["job_id"],
                "progress",
                task=task_id,
                helper=row["helper"],
                name=name_of(row["key"]),
                text=text,
            )

    def post(self, task_id: str, finding: NewFinding) -> None:
        with self.db.change() as change:
            row = self._task_row(task_id)
            if row["state"] != TaskState.RUNNING:
                return
            change.execute("update tasks set steps=steps+1 where id=?", task_id)
            self._add_finding(change, row, FindingKind.NOTE, finding)

    def copy_event(self, task_id: str, kind: str, sprite: str, seconds: float) -> None:
        """Recorded even after a stop, because the copy is still deleted then."""
        with self.db.change() as change:
            row = self._task_row(task_id)
            change.event(
                row["job_id"],
                f"copy_{kind}",
                task=task_id,
                helper=row["helper"],
                name=name_of(row["key"]),
                sprite=sprite,
                seconds=round(float(seconds), 3),
            )

    def job_event(self, job_id: str, kind: str, **data: str | int | float | None) -> None:
        """An event from the brain or the memory. Nothing is added to a stopped job, or for a
        call that belongs to no job, such as a question about a circle."""
        if self.db.closing:
            return
        row = self.db.one("select state from jobs where id=?", job_id)
        if row is None or row["state"] == JobState.STOPPED:
            return
        with self.db.change() as change:
            change.event(job_id, kind, **data)

    # Parts of a change

    def _move_job(
        self,
        change: Change,
        job_id: str,
        new: JobState,
        summary: str | None = None,
        why: str | None = None,
    ) -> None:
        check_job_move(self.state(job_id), new)
        change.execute(
            "update jobs set state=?, summary=coalesce(?, summary), why=coalesce(?, why)"
            " where id=?",
            new,
            summary,
            why,
            job_id,
        )
        change.event(job_id, "job_state", state=new, summary=summary, why=why)

    def _move_task(self, change: Change, row: Any, new: TaskState, why: str | None = None) -> None:
        check_task_move(TaskState(row["state"]), new)
        change.execute("update tasks set state=? where id=?", new, row["id"])
        change.event(
            row["job_id"],
            "task_state",
            task=row["id"],
            helper=row["helper"],
            name=name_of(row["key"]),
            state=new,
            why=why,
        )

    def _add_finding(self, change: Change, row: Any, kind: FindingKind, new: NewFinding) -> None:
        added = change.execute(
            "insert into findings(job_id, task_id, helper, kind, text, evidence, time)"
            " values(?,?,?,?,?,?,?)",
            row["job_id"],
            row["id"],
            row["helper"],
            kind,
            new.text,
            new.evidence,
            now(),
        )
        change.event(
            row["job_id"],
            "finding_posted",
            task=row["id"],
            helper=row["helper"],
            name=name_of(row["key"]),
            finding=added.lastrowid,
            type=kind,
            text=new.text,
        )

    def _check_notes(self, job_id: str, spec: TaskSpec) -> None:
        findings = {f.id: f for f in self.findings(job_id)}
        for note in spec.notes:
            if note not in findings:
                raise BadPlan(f"task {spec.key} was given a finding that is not from this job")
            finding = findings[note]
            if (
                spec.helper != Role.BUILDER
                and finding.helper == Role.BUILDER
                and finding.kind != FindingKind.RESULT
            ):
                raise BadPlan(f"{spec.helper} may only be given builder's result")

    def _task_rows(self, job_id: str) -> list[Any]:
        return self.db.all("select * from tasks where job_id=? order by seq", job_id)

    def _task_row(self, task_id: str) -> Any:
        return self.db.one("select * from tasks where id=?", task_id)

    def _task(self, row: Any) -> Task:
        return Task(
            id=row["id"],
            job_id=row["job_id"],
            key=row["key"],
            helper=Role(row["helper"]),
            brief=Brief.model_validate_json(row["brief"]),
            round=row["round"],
            depends_on=tuple(json.loads(row["depends_on"])),
            answers=ANSWERS.validate_json(row["answers"]),
        )

    def _view(self, row: Any) -> TaskView:
        task = self._task(row)
        return TaskView(
            id=task.id,
            key=task.key,
            helper=task.helper,
            round=task.round,
            state=TaskState(row["state"]),
            brief=task.brief,
            depends_on=task.depends_on,
            result=row["result"],
            why=row["why"],
            question=row["question"],
        )
