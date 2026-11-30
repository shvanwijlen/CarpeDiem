"""The storage interface every datastore implements.

The rest of the service (HTTP routes, auth, cleanup schedule) only ever talks
to this, so swapping SQLite for e.g. Postgres/Supabase means adding one class
next to sqlite.py and registering it in __init__.py - nothing else changes.
(A Cloudflare Worker + KV/D1 store doesn't go through this at all: it
re-implements the same HTTP API from server/README.md, and the Pi and phone
can't tell the difference.)

All times are Unix epoch seconds on the *server's* clock. Payloads are the
JSON objects the Pi pushed ({"sent_at", "data", "vessels", "system"}).
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Optional


@dataclass(frozen=True)
class StoredState:
    received_at: float
    payload: dict[str, Any]


@dataclass(frozen=True)
class StoredSnapshot:
    received_at: float
    jpeg: bytes


@dataclass(frozen=True)
class GridEvent:
    id: int
    occurred_at: float
    transition: str


@dataclass(frozen=True)
class GridSubscription:
    token: str
    enabled: bool
    start_minute: int
    end_minute: int
    timezone: str
    last_event_id: int


class Storage(ABC):
    @abstractmethod
    async def open(self) -> None:
        """Connect / create the schema. Called once before serving."""

    @abstractmethod
    async def close(self) -> None: ...

    @abstractmethod
    async def put_state(
        self, received_at: float, payload: dict[str, Any], keep_history: bool,
        grid_status: Optional[bool] = None,
    ) -> Optional[GridEvent]:
        """Replace latest state and persist any known grid-status transition."""

    @abstractmethod
    async def get_state(self) -> Optional[StoredState]:
        """The latest state, or None if nothing has been pushed yet."""

    @abstractmethod
    async def history(self, since: float, until: float, limit: int) -> list[StoredState]:
        """History rows with since <= received_at <= until, newest first."""

    @abstractmethod
    async def put_snapshot(self, name: str, received_at: float, jpeg: bytes) -> None:
        """Replace the latest snapshot for camera `name`."""

    @abstractmethod
    async def get_snapshot(self, name: str) -> Optional[StoredSnapshot]: ...

    @abstractmethod
    async def delete_history_before(self, cutoff: float) -> int:
        """Delete history rows older than `cutoff`; returns how many. Must never
        touch the latest state or the latest snapshots."""

    @abstractmethod
    async def history_count(self) -> int: ...

    @abstractmethod
    async def upsert_grid_subscription(
        self, token: str, enabled: bool, start_minute: int, end_minute: int,
        timezone: str,
    ) -> None: ...

    @abstractmethod
    async def grid_subscriptions(self) -> list[GridSubscription]: ...

    @abstractmethod
    async def grid_events_after(self, token: str) -> list[GridEvent]: ...

    @abstractmethod
    async def advance_grid_subscription(self, token: str, event_id: int) -> None: ...

    @abstractmethod
    async def delete_grid_subscription(self, token: str) -> None: ...
