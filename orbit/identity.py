"""A random id for this owner, kept in the database, so two computers never share names."""

import secrets
import sqlite3
from contextlib import closing
from pathlib import Path


def owner_id(path: Path) -> str:
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("create table if not exists meta(name text primary key, value text not null)")
        db.execute("insert or ignore into meta values('owner', ?)", (secrets.token_hex(4),))
        return str(db.execute("select value from meta where name='owner'").fetchone()[0])
