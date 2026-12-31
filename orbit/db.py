"""SQLite, and the rule that a change and its events are saved together.

One connection, used from the event loop thread only. A change never awaits, so changes cannot
interleave and event ids become visible in order.
"""

import asyncio
import json
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA = """
create table if not exists jobs(
  id text primary key, request text not null, state text not null, round integer not null,
  summary text, why text, created text not null);
create table if not exists tasks(
  seq integer primary key autoincrement, id text unique not null, job_id text not null,
  key text not null, helper text not null, brief text not null, round integer not null,
  depends_on text not null, notes text not null, state text not null, result text,
  reasoning text, why text, question text, answers text not null default '[]',
  steps integer not null default 0, unique(job_id, key));
create table if not exists findings(
  id integer primary key autoincrement, job_id text not null, task_id text not null,
  helper text not null, kind text not null, text text not null, evidence text not null,
  time text not null);
create table if not exists receipts(
  finding_id integer not null, task_id text not null, job_id text not null,
  helper text not null, time text not null, primary key(finding_id, task_id));
create table if not exists events(
  id integer primary key autoincrement, job_id text not null, kind text not null,
  data text not null, time text not null);
create table if not exists asked(
  id integer primary key autoincrement, job_id text not null, question text not null, answer text);
create table if not exists shared(
  id integer primary key autoincrement, job_id text not null, author text not null,
  role text not null, text text not null, time text not null);
create table if not exists talks(
  id integer primary key autoincrement, words text not null, answer text not null,
  time text not null);
create table if not exists given(job_id text primary key, text text not null);
create table if not exists options(name text primary key, value text not null);
create table if not exists team(
  role text primary key, model text not null, effort text not null, tries integer not null);
create table if not exists spend(
  id integer primary key autoincrement, job_id text not null, usd real not null,
  time text not null);
create table if not exists model_calls(
  id integer primary key autoincrement, job_id text not null, role text not null,
  model text not null, switched_from text, input_tokens integer not null,
  output_tokens integer not null, seconds real not null, time text not null);
create table if not exists visits(
  job_id text primary key, who text not null, origin text not null, time text not null);
create index if not exists calls_by_job on model_calls(job_id);
create index if not exists events_by_job on events(job_id);
create index if not exists tasks_by_job on tasks(job_id);
create index if not exists findings_by_job on findings(job_id);
"""

ADD_ONLY = ("findings", "receipts", "events")


def now() -> str:
    return datetime.now(UTC).isoformat()


class Change:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def execute(self, sql: str, *values: object) -> sqlite3.Cursor:
        return self._connection.execute(sql, values)

    def event(self, job_id: str, kind: str, **data: str | int | float | None) -> None:
        self.execute(
            "insert into events(job_id, kind, data, time) values(?,?,?,?)",
            job_id,
            kind,
            json.dumps(data),
            now(),
        )


class Database:
    def __init__(self, path: Path) -> None:
        self._connection = sqlite3.connect(path, isolation_level=None)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("pragma journal_mode=wal")
        self._connection.executescript(SCHEMA)
        for table in ADD_ONLY:
            for action in ("update", "delete"):
                self._connection.execute(
                    f"create trigger if not exists {table}_no_{action} before {action} on {table}"
                    f" begin select raise(abort, '{table} are add-only'); end"
                )
        self.changed = asyncio.Event()
        self.closing = False

    @contextmanager
    def change(self) -> Generator[Change]:
        self._connection.execute("begin immediate")
        try:
            yield Change(self._connection)
            self._connection.execute("commit")
        except BaseException:
            self._connection.execute("rollback")
            raise
        self._wake()

    def one(self, sql: str, *values: object) -> Any:
        return self._connection.execute(sql, values).fetchone()

    def all(self, sql: str, *values: object) -> list[Any]:
        return self._connection.execute(sql, values).fetchall()

    def close(self) -> None:
        self.closing = True
        self._wake()
        self._connection.close()

    def _wake(self) -> None:
        self.changed.set()
        self.changed = asyncio.Event()
