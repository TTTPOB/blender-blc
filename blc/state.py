"""Local SQLite state for sessions and managed Blender instances."""

import json
import os
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass

from .errors import ConfigError
from .paths import state_db_path

Session = tuple[str, str]
SESSION_ENV_VARS = (("dsh", "DSH_SESSION_ID"),)
MAX_SESSIONS_PER_HARNESS = 9999


@dataclass(frozen=True)
class StartedInstance:
    instance: str
    pid: int
    launch: tuple[str, ...]
    host: str
    port: int
    started_at: float
    started_by_session: Session | None


def current_session() -> Session | None:
    for harness, variable in SESSION_ENV_VARS:
        if session_id := os.environ.get(variable):
            return harness, session_id
    return None


def _migrate(db: sqlite3.Connection) -> None:
    if db.execute("PRAGMA user_version").fetchone()[0] == 1:
        return
    with db:
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 1:
            return
        if version != 0:
            raise ConfigError(
                "unsupported_state_version", f"Unsupported state database version: {version}",
                stage="session",
            )
        db.execute("""
            CREATE TABLE sessions (
                harness TEXT NOT NULL, session_id TEXT NOT NULL, instance TEXT NOT NULL,
                updated_at REAL NOT NULL, PRIMARY KEY (harness, session_id)
            )
        """)
        db.execute("""
            CREATE TABLE started (
                instance TEXT NOT NULL PRIMARY KEY, pid INTEGER NOT NULL,
                launch TEXT NOT NULL, host TEXT NOT NULL, port INTEGER NOT NULL,
                started_at REAL NOT NULL, started_by_session TEXT
            )
        """)
        db.execute("PRAGMA user_version = 1")


@contextmanager
def _open_state(*, create: bool = False) -> Iterator[sqlite3.Connection | None]:
    path = state_db_path()
    if not create and not path.exists():
        # Reads must not create the database.
        yield None
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path, timeout=5)) as db:
            _migrate(db)
            yield db
    except (OSError, sqlite3.DatabaseError) as exc:
        raise ConfigError(
            "state_access_failed", f"Cannot access state database: {exc}",
            stage="session", path=str(path),
        ) from exc


def get_session_instance(session: Session) -> str | None:
    with _open_state() as db:
        if db is None:
            return None
        row = db.execute(
            "SELECT instance FROM sessions WHERE harness = ? AND session_id = ?", session,
        ).fetchone()
        return row[0] if row is not None else None


def set_session_instance(session: Session, instance: str) -> None:
    with _open_state(create=True) as db, db:
        db.execute("""
            INSERT INTO sessions (harness, session_id, instance, updated_at) VALUES (?, ?, ?, ?)
            ON CONFLICT (harness, session_id) DO UPDATE SET
                instance = excluded.instance, updated_at = excluded.updated_at
        """, (*session, instance, time.time()))
        db.execute("""
            DELETE FROM sessions WHERE rowid IN (
                SELECT rowid FROM sessions WHERE harness = ?
                ORDER BY updated_at DESC, rowid DESC LIMIT -1 OFFSET ?
            )
        """, (session[0], MAX_SESSIONS_PER_HARNESS))


def record_started(
    instance: str, pid: int, launch: tuple[str, ...], host: str, port: int,
    started_by_session: Session | None = None,
) -> None:
    session_json = None if started_by_session is None else json.dumps(started_by_session)
    with _open_state(create=True) as db, db:
        db.execute("""
            INSERT INTO started VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (instance) DO UPDATE SET
                pid = excluded.pid, launch = excluded.launch, host = excluded.host,
                port = excluded.port, started_at = excluded.started_at,
                started_by_session = excluded.started_by_session
        """, (instance, pid, json.dumps(launch), host, port, time.time(), session_json))


def get_started(instance: str) -> StartedInstance | None:
    with _open_state() as db:
        if db is None:
            return None
        row = db.execute("""
            SELECT pid, launch, host, port, started_at, started_by_session
            FROM started WHERE instance = ?
        """, (instance,)).fetchone()
    if row is None:
        return None
    pid, launch, host, port, started_at, session = row
    return StartedInstance(
        instance, pid, tuple(json.loads(launch)), host, port, started_at,
        None if session is None else tuple(json.loads(session)),
    )


def clear_started(instance: str) -> None:
    with _open_state() as db:
        if db is not None:
            with db:
                db.execute("DELETE FROM started WHERE instance = ?", (instance,))
