"""SQLite storage - one file on the NAS volume, no extra service to run.

Uses the stdlib sqlite3 on a worker thread (asyncio.to_thread) behind a lock:
the write rate is a handful of small rows a minute, so a single connection is
plenty and keeps this dependency-free.
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Callable, Optional, TypeVar

from .base import GridEvent, GridSubscription, Storage, StoredSnapshot, StoredState

T = TypeVar("T")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS state (
    id          INTEGER PRIMARY KEY CHECK (id = 1),
    received_at REAL NOT NULL,
    payload     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    received_at REAL NOT NULL,
    payload     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS history_received_at ON history (received_at);
CREATE TABLE IF NOT EXISTS snapshot (
    name        TEXT PRIMARY KEY,
    received_at REAL NOT NULL,
    jpeg        BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS grid_status (
    id          INTEGER PRIMARY KEY CHECK (id = 1),
    on_grid     INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS grid_event (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    occurred_at REAL NOT NULL,
    transition  TEXT NOT NULL CHECK (transition IN ('lost', 'restored'))
);
CREATE TABLE IF NOT EXISTS grid_subscription (
    token          TEXT PRIMARY KEY,
    enabled        INTEGER NOT NULL,
    start_minute   INTEGER NOT NULL,
    end_minute     INTEGER NOT NULL,
    timezone       TEXT NOT NULL,
    last_event_id  INTEGER NOT NULL
);
"""


class SqliteStorage(Storage):
    def __init__(self, path: str) -> None:
        self._path = path
        self._db: Optional[sqlite3.Connection] = None
        self._lock = threading.Lock()

    async def _run(self, fn: Callable[[sqlite3.Connection], T]) -> T:
        def locked() -> T:
            with self._lock:
                assert self._db is not None, "SqliteStorage used before open()"
                return fn(self._db)
        return await asyncio.to_thread(locked)

    async def open(self) -> None:
        def _open() -> sqlite3.Connection:
            if self._path != ":memory:":
                Path(self._path).parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(self._path, check_same_thread=False, isolation_level=None)
            # auto_vacuum only takes effect on a database with no tables yet,
            # so it must come first; INCREMENTAL lets cleanup hand freed pages
            # back to the NAS (see delete_history_before).
            db.execute("PRAGMA auto_vacuum = INCREMENTAL")
            db.execute("PRAGMA journal_mode = WAL")
            db.execute("PRAGMA synchronous = NORMAL")
            db.executescript(_SCHEMA)
            return db
        self._db = await asyncio.to_thread(_open)

    async def close(self) -> None:
        if self._db is not None:
            await asyncio.to_thread(self._db.close)
            self._db = None

    async def put_state(
        self, received_at: float, payload: dict[str, Any], keep_history: bool,
        grid_status: Optional[bool] = None,
    ) -> Optional[GridEvent]:
        body = json.dumps(payload, separators=(",", ":"))

        def _put(db: sqlite3.Connection) -> Optional[GridEvent]:
            event: Optional[GridEvent] = None
            db.execute("BEGIN")
            db.execute(
                "INSERT INTO state (id, received_at, payload) VALUES (1, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET received_at = excluded.received_at, payload = excluded.payload",
                (received_at, body))
            if keep_history:
                db.execute("INSERT INTO history (received_at, payload) VALUES (?, ?)", (received_at, body))
            if grid_status is not None:
                row = db.execute("SELECT on_grid FROM grid_status WHERE id = 1").fetchone()
                if row is not None and bool(row[0]) != grid_status:
                    transition = "lost" if grid_status is False else "restored"
                    cursor = db.execute(
                        "INSERT INTO grid_event (occurred_at, transition) VALUES (?, ?)",
                        (received_at, transition),
                    )
                    event = GridEvent(cursor.lastrowid, received_at, transition)
                db.execute(
                    "INSERT INTO grid_status (id, on_grid) VALUES (1, ?) "
                    "ON CONFLICT(id) DO UPDATE SET on_grid = excluded.on_grid",
                    (int(grid_status),),
                )
            db.execute("COMMIT")
            return event
        return await self._run(_put)

    async def get_state(self) -> Optional[StoredState]:
        row = await self._run(lambda db: db.execute("SELECT received_at, payload FROM state WHERE id = 1").fetchone())
        return StoredState(row[0], json.loads(row[1])) if row else None

    async def history(self, since: float, until: float, limit: int) -> list[StoredState]:
        rows = await self._run(lambda db: db.execute(
            "SELECT received_at, payload FROM history WHERE received_at >= ? AND received_at <= ? "
            "ORDER BY received_at DESC LIMIT ?", (since, until, limit)).fetchall())
        return [StoredState(r[0], json.loads(r[1])) for r in rows]

    async def put_snapshot(self, name: str, received_at: float, jpeg: bytes) -> None:
        await self._run(lambda db: db.execute(
            "INSERT INTO snapshot (name, received_at, jpeg) VALUES (?, ?, ?) "
            "ON CONFLICT(name) DO UPDATE SET received_at = excluded.received_at, jpeg = excluded.jpeg",
            (name, received_at, jpeg)))

    async def get_snapshot(self, name: str) -> Optional[StoredSnapshot]:
        row = await self._run(lambda db: db.execute(
            "SELECT received_at, jpeg FROM snapshot WHERE name = ?", (name,)).fetchone())
        return StoredSnapshot(row[0], bytes(row[1])) if row else None

    async def delete_history_before(self, cutoff: float) -> int:
        def _delete(db: sqlite3.Connection) -> int:
            deleted = db.execute("DELETE FROM history WHERE received_at < ?", (cutoff,)).rowcount
            if deleted:
                db.execute("PRAGMA incremental_vacuum")
            return deleted
        return await self._run(_delete)

    async def history_count(self) -> int:
        return (await self._run(lambda db: db.execute("SELECT COUNT(*) FROM history").fetchone()))[0]

    async def upsert_grid_subscription(
        self, token: str, enabled: bool, start_minute: int, end_minute: int,
        timezone: str,
    ) -> None:
        def _upsert(db: sqlite3.Connection) -> None:
            db.execute("BEGIN")
            latest = db.execute("SELECT COALESCE(MAX(id), 0) FROM grid_event").fetchone()[0]
            row = db.execute(
                "SELECT enabled, last_event_id FROM grid_subscription WHERE token = ?", (token,)
            ).fetchone()
            cursor = latest if row is None or not enabled or not row[0] else row[1]
            db.execute(
                "INSERT INTO grid_subscription "
                "(token, enabled, start_minute, end_minute, timezone, last_event_id) "
                "VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(token) DO UPDATE SET enabled = excluded.enabled, "
                "start_minute = excluded.start_minute, end_minute = excluded.end_minute, "
                "timezone = excluded.timezone, last_event_id = excluded.last_event_id",
                (token, int(enabled), start_minute, end_minute, timezone, cursor),
            )
            db.execute("COMMIT")
        await self._run(_upsert)

    async def grid_subscriptions(self) -> list[GridSubscription]:
        rows = await self._run(lambda db: db.execute(
            "SELECT token, enabled, start_minute, end_minute, timezone, last_event_id "
            "FROM grid_subscription WHERE enabled = 1"
        ).fetchall())
        return [GridSubscription(r[0], bool(r[1]), r[2], r[3], r[4], r[5]) for r in rows]

    async def grid_events_after(self, token: str) -> list[GridEvent]:
        rows = await self._run(lambda db: db.execute(
            "SELECT event.id, event.occurred_at, event.transition "
            "FROM grid_event AS event "
            "JOIN grid_subscription AS subscription ON subscription.token = ? "
            "WHERE event.id > subscription.last_event_id ORDER BY event.id",
            (token,),
        ).fetchall())
        return [GridEvent(r[0], r[1], r[2]) for r in rows]

    async def advance_grid_subscription(self, token: str, event_id: int) -> None:
        await self._run(lambda db: db.execute(
            "UPDATE grid_subscription SET last_event_id = MAX(last_event_id, ?) WHERE token = ?",
            (event_id, token),
        ))

    async def delete_grid_subscription(self, token: str) -> None:
        await self._run(lambda db: db.execute("DELETE FROM grid_subscription WHERE token = ?", (token,)))
