import sqlite3
from collections.abc import Generator
from contextlib import closing
from pathlib import Path

import pytest

from orbit.db import Database


@pytest.fixture
def db(tmp_path: Path) -> Generator[Database]:
    with closing(Database(tmp_path / "o.db")) as opened:
        yield opened


def count(db: Database, table: str) -> int:
    return db.one(f"select count(*) as n from {table}")["n"]


def add_job(db: Database) -> None:
    with db.change() as change:
        change.execute(
            "insert into jobs(id, request, state, round, created) values('j','r','queued',0,'t')"
        )
        change.event("j", "job_created")


def test_it_runs_in_wal_mode(db: Database) -> None:
    assert db.one("pragma journal_mode")["journal_mode"] == "wal"


def test_a_change_and_its_event_are_saved_together_or_not_at_all(db: Database) -> None:
    with pytest.raises(RuntimeError), db.change() as change:
        change.execute(
            "insert into jobs(id, request, state, round, created) values('j','r','queued',0,'t')"
        )
        change.event("j", "job_created")
        raise RuntimeError("crash half way")
    assert (count(db, "jobs"), count(db, "events")) == (0, 0)
    add_job(db)
    assert (count(db, "jobs"), count(db, "events")) == (1, 1)


@pytest.mark.parametrize("statement", ["update findings set text = 'x'", "delete from findings"])
def test_findings_are_add_only(db: Database, statement: str) -> None:
    with db.change() as change:
        change.execute(
            "insert into findings(job_id, task_id, helper, kind, text, evidence, time)"
            " values('j','t','scout','note','x','','t')"
        )
    with pytest.raises(sqlite3.IntegrityError), db.change() as change:
        change.execute(statement)
