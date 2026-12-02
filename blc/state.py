"""Local SQLite state for sessions and managed Blender instances."""

import json
import os
import socket
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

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


_SCHEMA_VERSION = 1
_MIGRATIONS = (
    ("""
        CREATE TABLE IF NOT EXISTS sessions (
            harness TEXT NOT NULL, session_id TEXT NOT NULL, instance TEXT NOT NULL,
            updated_at REAL NOT NULL, PRIMARY KEY (harness, session_id)
        )
    """, ()),
    ("""
        CREATE TABLE IF NOT EXISTS started (
            instance TEXT NOT NULL PRIMARY KEY, pid INTEGER NOT NULL,
            launch TEXT NOT NULL, host TEXT NOT NULL, port INTEGER NOT NULL,
            started_at REAL NOT NULL, started_by_session TEXT
        )
    """, ()),
    (f"PRAGMA user_version = {_SCHEMA_VERSION}", ()),
)
_Statement = tuple[str, tuple[str | int | float | None, ...]]


def _checked_version(db: sqlite3.Connection) -> int:
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version > _SCHEMA_VERSION:
        raise ConfigError(
            "unsupported_state_version", f"Unsupported state database version: {version}",
            stage="session",
        )
    return version


@contextmanager
def _open_state(path: Path) -> Iterator[sqlite3.Connection | None]:
    if not path.exists():
        yield None
        return
    try:
        with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)) as db:
            yield db if _checked_version(db) == _SCHEMA_VERSION else None
    except (OSError, sqlite3.DatabaseError) as exc:
        raise ConfigError(
            "state_access_failed", f"Cannot access state database: {exc}",
            stage="session", path=str(path),
        ) from exc


def _has_table(db: sqlite3.Connection, table: str) -> bool:
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,),
    ).fetchone() is not None


def _write(path: Path, *statements: _Statement, create: bool = True) -> None:
    batch = (*_MIGRATIONS, *statements)
    if (address := os.environ.get("DSH_SQLITE_BROKER")) is not None:
        # Check the schema without opening a local write connection.
        with _open_state(path):
            pass
        request = {
            "db": str(path.absolute()),
            "statements": [{"sql": sql, "params": params} for sql, params in batch],
        }
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.settimeout(10)
                connection.connect(address)
                connection.sendall((json.dumps(request) + "\n").encode("utf-8"))
                with connection.makefile("rb") as response:
                    reply = json.loads(response.readline())
        except (OSError, ValueError) as exc:
            raise ConfigError(
                "state_broker_failed", f"SQLite broker at {address}: {exc}", stage="session",
            ) from exc
        if not reply["ok"]:
            raise ConfigError(
                "state_broker_failed", f"SQLite broker at {address}: {reply['error']}",
                stage="session",
            )
        return

    try:
        if not create and not path.exists():
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path, timeout=5)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            _checked_version(db)
            for sql, params in batch:
                db.execute(sql, params)
    except (OSError, sqlite3.DatabaseError) as exc:
        raise ConfigError(
            "state_access_failed", f"Cannot access state database: {exc}",
            stage="session", path=str(path),
        ) from exc


def get_session_instance(session: Session) -> str | None:
    with _open_state(state_db_path()) as db:
        if db is None or not _has_table(db, "sessions"):
            return None
        row = db.execute(
            "SELECT instance FROM sessions WHERE harness = ? AND session_id = ?", session,
        ).fetchone()
        return row[0] if row is not None else None


def set_session_instance(session: Session, instance: str) -> None:
    _write(
        state_db_path(),
        ("""
            INSERT INTO sessions (harness, session_id, instance, updated_at) VALUES (?, ?, ?, ?)
            ON CONFLICT (harness, session_id) DO UPDATE SET
                instance = excluded.instance, updated_at = excluded.updated_at
        """, (*session, instance, time.time())),
        ("""
            DELETE FROM sessions WHERE rowid IN (
                SELECT rowid FROM sessions WHERE harness = ?
                ORDER BY updated_at DESC, rowid DESC LIMIT -1 OFFSET ?
            )
        """, (session[0], MAX_SESSIONS_PER_HARNESS)),
    )


def record_started(
    instance: str, pid: int, launch: tuple[str, ...], host: str, port: int,
    started_by_session: Session | None = None,
) -> None:
    session_json = None if started_by_session is None else json.dumps(started_by_session)
    _write(
        state_db_path(),
        ("""
            INSERT INTO started VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (instance) DO UPDATE SET
                pid = excluded.pid, launch = excluded.launch, host = excluded.host,
                port = excluded.port, started_at = excluded.started_at,
                started_by_session = excluded.started_by_session
        """, (instance, pid, json.dumps(launch), host, port, time.time(), session_json)),
    )


def get_started(instance: str) -> StartedInstance | None:
    with _open_state(state_db_path()) as db:
        if db is None or not _has_table(db, "started"):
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
    _write(state_db_path(), ("DELETE FROM started WHERE instance = ?", (instance,)), create=False)
