"""HTTP API of the CarpeDiem store (v1). The wire contract is what matters:
the Pi and the phone only know these routes, so any server that implements
them - this one on the Synology, or later a Cloudflare Worker / Supabase edge
function - is interchangeable. See server/README.md for the full description.

    PUT  /v1/state                      Pi -> store   (write key)
    GET  /v1/state                      phone <- store (read key)
    GET  /v1/history?since=&until=&limit=              (read key)
    PUT  /v1/cam/<name>/snapshot        JPEG body      (write key)
    GET  /v1/cam/<name>/snapshot.jpg                   (read key)
    GET  /health                        unauthenticated liveness probe
    GET  /privacy                       the phone app's privacy policy (public, static)
    GET  /query                         browser UI to query state/history (page is public, data needs the read key)

Keys travel in an `X-API-Key` header. GET needs the read key, PUT the write
key. Timestamps are Unix seconds on the store's own clock, and the store
computes `age_seconds` itself, so neither the Pi's nor the phone's clock has
to be right for the "is this data old?" decision.
"""
from __future__ import annotations

import asyncio
import contextlib
import hmac
import logging
import re
import time
from pathlib import Path
from typing import Awaitable, Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aiohttp import web

from .config import StoreConfig
from .grid_alerts import build_grid_notification, grid_status, in_alarm_window, send_expo_push, valid_expo_token
from .storage import Storage

log = logging.getLogger("carpediem_store")

MAX_STATE_BYTES = 1024 * 1024
MAX_SNAPSHOT_BYTES = 4 * 1024 * 1024
MAX_HISTORY_LIMIT = 1000
_CAM_NAME = re.compile(r"^[a-z0-9_-]{1,32}$")
_GRID_SUBSCRIPTION_PATH = "/v1/grid-alert/subscription"
_MAX_SUBSCRIPTION_BYTES = 2048
PRIVACY_PAGE = Path(__file__).parent / "static" / "privacy.html"
QUERY_PAGE = Path(__file__).parent / "static" / "query.html"

Clock = Callable[[], float]
PushSender = Callable[[str, dict[str, object]], Awaitable[bool]]


def _authorized(request: web.Request, cfg: StoreConfig) -> bool:
    is_read = request.method in ("GET", "HEAD") or (
        request.method == "PUT" and request.path == _GRID_SUBSCRIPTION_PATH)
    expected = cfg.read_api_key if is_read else cfg.write_api_key
    supplied = request.headers.get("X-API-Key", "")
    # Constant-time, so response timing can't be used to guess a key.
    return hmac.compare_digest(supplied.encode(), expected.encode())


def _error(message: str, status: int) -> web.Response:
    return web.json_response({"error": message}, status=status)


def create_app(
    cfg: StoreConfig, storage: Storage, clock: Clock = time.time,
    push_sender: PushSender | None = None,
) -> web.Application:
    @web.middleware
    async def auth(request: web.Request, handler):
        if request.path.startswith("/v1/") and not _authorized(request, cfg):
            is_read = request.method in ("GET", "HEAD") or (
                request.method == "PUT" and request.path == _GRID_SUBSCRIPTION_PATH)
            which = "read" if is_read else "write"
            return _error(f"missing or wrong {which} API key", 401)
        return await handler(request)

    app = web.Application(middlewares=[auth], client_max_size=MAX_SNAPSHOT_BYTES)
    last_history_at = 0.0  # in-memory only: after a restart the first push is simply kept
    dispatch_lock = asyncio.Lock()

    async def dispatch_grid_alerts() -> None:
        async with dispatch_lock:
            for subscription in await storage.grid_subscriptions():
                events = await storage.grid_events_after(subscription.token)
                if not events:
                    continue
                now = clock()
                if not in_alarm_window(
                    now, subscription.timezone, subscription.start_minute, subscription.end_minute,
                ):
                    continue
                notification = build_grid_notification(
                    events, subscription.timezone, subscription.start_minute, subscription.end_minute,
                )
                try:
                    accepted = (
                        await push_sender(subscription.token, notification)
                        if push_sender is not None
                        else await send_expo_push(subscription.token, notification, cfg.expo_access_token)
                    )
                except Exception:
                    log.exception("grid alert push failed; will retry for subscription")
                    continue
                if not accepted:
                    log.info("removing unregistered Expo Push token")
                    await storage.delete_grid_subscription(subscription.token)
                    continue
                await storage.advance_grid_subscription(subscription.token, events[-1].id)

    async def health(_: web.Request) -> web.Response:
        return web.json_response({"ok": True})

    async def privacy(_: web.Request) -> web.FileResponse:
        # The iPhone app's public privacy policy (App Store Connect wants a URL). Deliberately open: it
        # isn't under /v1/, so the API-key check doesn't apply, and it holds nothing but static text.
        return web.FileResponse(PRIVACY_PAGE, headers={"Cache-Control": "public, max-age=3600"})

    async def query_page(_: web.Request) -> web.FileResponse:
        # Browser UI for the store. The page itself is static and holds no data; it asks for the read key
        # and calls /v1/state and /v1/history from the same origin, so those stay behind the key check.
        return web.FileResponse(QUERY_PAGE, headers={"Cache-Control": "no-cache"})

    async def put_state(request: web.Request) -> web.Response:
        nonlocal last_history_at
        body = await request.read()
        if len(body) > MAX_STATE_BYTES:
            return _error("state too large", 413)
        try:
            incoming = await request.json()
        except ValueError:
            return _error("body must be JSON", 400)
        if not isinstance(incoming, dict) or not isinstance(incoming.get("data"), dict):
            return _error('expected {"data": {...}, "vessels": {...}?, "system": {...}?}', 400)
        for optional in ("vessels", "system"):
            if incoming.get(optional) is not None and not isinstance(incoming[optional], dict):
                return _error(f"'{optional}' must be an object", 400)

        now = clock()
        payload = {
            "sent_at": incoming.get("sent_at"),
            "data": incoming["data"],
            "vessels": incoming.get("vessels"),
            "system": incoming.get("system"),
        }
        keep_history = cfg.history_interval_seconds > 0 and now - last_history_at >= cfg.history_interval_seconds
        transition = await storage.put_state(now, payload, keep_history, grid_status(payload["data"]))
        if keep_history:
            last_history_at = now
        if transition is not None:
            await dispatch_grid_alerts()
        return web.json_response({"ok": True, "server_time": now})

    async def put_grid_subscription(request: web.Request) -> web.Response:
        body = await request.read()
        if len(body) > _MAX_SUBSCRIPTION_BYTES:
            return _error("subscription request too large", 413)
        try:
            incoming = await request.json()
        except ValueError:
            return _error("body must be JSON", 400)
        if not isinstance(incoming, dict):
            return _error("expected a subscription object", 400)
        token = incoming.get("token")
        enabled = incoming.get("enabled")
        start = incoming.get("start_minute")
        end = incoming.get("end_minute")
        timezone = incoming.get("timezone")
        if not valid_expo_token(token):
            return _error("token must be a valid Expo Push token", 400)
        if not isinstance(enabled, bool):
            return _error("'enabled' must be a boolean", 400)
        if type(start) is not int or type(end) is not int or not (0 <= start < 1440 and 0 <= end < 1440):
            return _error("'start_minute' and 'end_minute' must be minutes from 0 to 1439", 400)
        if start == end:
            return _error("alarm window start and end must differ", 400)
        if not isinstance(timezone, str) or len(timezone) > 128:
            return _error("'timezone' must be a valid IANA timezone", 400)
        try:
            ZoneInfo(timezone)
        except (ZoneInfoNotFoundError, ValueError):
            return _error("'timezone' must be a valid IANA timezone", 400)
        await storage.upsert_grid_subscription(token, enabled, start, end, timezone)
        await dispatch_grid_alerts()
        return web.json_response({"ok": True})

    async def get_state(_: web.Request) -> web.Response:
        now = clock()
        stored = await storage.get_state()
        if stored is None:
            body = {"server_time": now, "received_at": None, "age_seconds": None,
                    "sent_at": None, "data": {}, "vessels": None, "system": None}
        else:
            body = {"server_time": now, "received_at": stored.received_at,
                    "age_seconds": max(0.0, now - stored.received_at), **stored.payload}
        response = web.json_response(body, headers={"Cache-Control": "no-store"})
        response.enable_compression()
        return response

    async def get_history(request: web.Request) -> web.Response:
        try:
            since = float(request.query.get("since", 0))
            until = float(request.query.get("until", clock()))
            limit = min(int(request.query.get("limit", 100)), MAX_HISTORY_LIMIT)
        except ValueError:
            return _error("since/until must be numbers (Unix seconds), limit a whole number", 400)
        rows = await storage.history(since, until, max(limit, 1))
        response = web.json_response({"states": [{"received_at": r.received_at, **r.payload} for r in rows]})
        response.enable_compression()
        return response

    def _cam_name(request: web.Request) -> str | None:
        name = request.match_info["name"]
        return name if _CAM_NAME.match(name) else None

    async def put_snapshot(request: web.Request) -> web.Response:
        name = _cam_name(request)
        if name is None:
            return _error("camera name must be 1-32 characters of a-z 0-9 _ -", 400)
        jpeg = await request.read()
        if not jpeg.startswith(b"\xff\xd8"):
            return _error("body must be a JPEG image", 400)
        await storage.put_snapshot(name, clock(), jpeg)
        return web.json_response({"ok": True})

    async def get_snapshot(request: web.Request) -> web.Response:
        name = _cam_name(request)
        if name is None:
            return _error("camera name must be 1-32 characters of a-z 0-9 _ -", 400)
        stored = await storage.get_snapshot(name)
        if stored is None:
            return _error("no snapshot stored for this camera yet", 404)
        return web.Response(body=stored.jpeg, content_type="image/jpeg", headers={
            "Cache-Control": "no-store",
            "X-Snapshot-Age-Seconds": f"{max(0.0, clock() - stored.received_at):.0f}",
        })

    app.router.add_get("/health", health)
    app.router.add_get("/privacy", privacy)
    app.router.add_get("/query", query_page)
    app.router.add_put("/v1/state", put_state)
    app.router.add_get("/v1/state", get_state)
    app.router.add_get("/v1/history", get_history)
    app.router.add_put(_GRID_SUBSCRIPTION_PATH, put_grid_subscription)
    app.router.add_put("/v1/cam/{name}/snapshot", put_snapshot)
    app.router.add_get("/v1/cam/{name}/snapshot.jpg", get_snapshot)

    async def lifecycle(app: web.Application):
        await storage.open()
        cleanup_task = asyncio.create_task(_cleanup_loop(cfg, storage, clock)) if cfg.cleanup_enabled else None
        async def grid_alert_loop() -> None:
            while True:
                try:
                    await dispatch_grid_alerts()
                except Exception:
                    log.exception("grid alert schedule check failed; will retry")
                await asyncio.sleep(cfg.grid_alert_check_interval_seconds)

        grid_alert_task = asyncio.create_task(grid_alert_loop())
        if cfg.cleanup_enabled:
            log.info("cleanup: deleting history older than %d days, checked every %d min",
                     cfg.retention_days, cfg.cleanup_interval_minutes)
        else:
            log.info("cleanup: RETENTION_DAYS=-1, history is never deleted")
        yield
        if cleanup_task is not None:
            cleanup_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await cleanup_task
        grid_alert_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await grid_alert_task
        await storage.close()

    app.cleanup_ctx.append(lifecycle)
    return app


async def run_cleanup(cfg: StoreConfig, storage: Storage, clock: Clock = time.time) -> int:
    """One cleanup pass. Returns the number of history rows deleted (0 when
    RETENTION_DAYS=-1)."""
    if not cfg.cleanup_enabled:
        return 0
    cutoff = clock() - cfg.retention_days * 86400
    deleted = await storage.delete_history_before(cutoff)
    if deleted:
        log.info("cleanup: deleted %d history rows older than %d days", deleted, cfg.retention_days)
    return deleted


async def _cleanup_loop(cfg: StoreConfig, storage: Storage, clock: Clock) -> None:
    while True:
        try:
            await run_cleanup(cfg, storage, clock)
        except Exception:  # noqa: BLE001 - a failed pass must not stop the schedule
            log.exception("cleanup failed, will retry")
        await asyncio.sleep(cfg.cleanup_interval_minutes * 60)
