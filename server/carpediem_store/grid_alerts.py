"""Grid transition interpretation, quiet-window scheduling, and Expo push delivery."""
from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp

from .config import StoreConfig
from .storage import GridEvent

log = logging.getLogger("carpediem_store")
_EXPO_TOKEN = re.compile(r"^(?:Expo|Exponent)PushToken\[[A-Za-z0-9._=-]{1,256}\]$")
_EXPO_PUSH_URL = "https://exp.host/--/api/v2/push/send"


def grid_status(data: dict[str, Any]) -> bool | None:
    """Return True for grid, False for a known non-grid source, None if unknown."""
    source = data.get("Active input source")
    if isinstance(source, bool) or not isinstance(source, (int, float)):
        return None
    if isinstance(source, float) and not source.is_integer():
        return None
    source = int(source)
    if source == 1:
        return True
    if source in (2, 3, 240):
        return False
    return None


def valid_expo_token(token: object) -> bool:
    return isinstance(token, str) and len(token) <= 512 and _EXPO_TOKEN.fullmatch(token) is not None


def in_alarm_window(timestamp: float, timezone: str, start_minute: int, end_minute: int) -> bool:
    local = datetime.fromtimestamp(timestamp, ZoneInfo(timezone))
    minute = local.hour * 60 + local.minute
    if start_minute < end_minute:
        return start_minute <= minute < end_minute
    return minute >= start_minute or minute < end_minute


def build_grid_notification(
    events: list[GridEvent], timezone: str, start_minute: int, end_minute: int,
) -> dict[str, object]:
    zone = ZoneInfo(timezone)
    labeled = [
        (event, datetime.fromtimestamp(event.occurred_at, zone).strftime("%H:%M"))
        for event in events
    ]
    buffered = any(
        not in_alarm_window(event.occurred_at, timezone, start_minute, end_minute)
        for event in events
    )
    labels = [f"Grid {event.transition} at {local_time}" for event, local_time in labeled]
    if len(labels) == 1:
        title = "Grid lost" if events[0].transition == "lost" else "Grid restored"
        body = labels[0] + (" (local time)." if buffered else " (local time).")
    else:
        title = "Grid status update"
        shown = labels if len(labels) <= 5 else labels[:2] + [f"{len(labels) - 3} other changes"] + labels[-1:]
        body = "Summary: " + "; ".join(shown) + "."
    if buffered:
        body += " Held until your alarm window."
    return {
        "title": title,
        "body": body[:240],
        "sound": "default",
        "priority": "high",
        "channelId": "grid-alerts",
        "data": {
            "type": "grid-transition",
            "events": [
                {"id": event.id, "transition": event.transition, "occurred_at": event.occurred_at}
                for event in events
            ],
        },
    }


async def send_expo_push(
    token: str, notification: dict[str, object], access_token: str = "",
) -> bool:
    """Send one Expo notification. False means Expo says the device token is invalid."""
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if access_token:
        headers["Authorization"] = f"Bearer {access_token}"
    message = {"to": token, **notification}
    timeout = aiohttp.ClientTimeout(total=15)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(_EXPO_PUSH_URL, json=[message], headers=headers) as response:
            if response.status != 200:
                details = await response.text()
                raise RuntimeError(f"Expo Push returned HTTP {response.status}: {details[:300]}")
            result = await response.json(content_type=None)
    tickets = result.get("data") if isinstance(result, dict) else None
    if not isinstance(tickets, list) or not tickets or not isinstance(tickets[0], dict):
        raise RuntimeError("Expo Push returned an invalid ticket response")
    ticket = tickets[0]
    if ticket.get("status") == "ok":
        return True
    details = ticket.get("details")
    error = details.get("error") if isinstance(details, dict) else None
    if error == "DeviceNotRegistered":
        return False
    raise RuntimeError(f"Expo Push rejected notification: {ticket.get('message', 'unknown error')}")
