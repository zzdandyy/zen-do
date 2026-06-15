"""Shared utilities for the server AI pipeline."""

import json
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo

LOCAL_TZ = ZoneInfo("Asia/Shanghai")


def local_time(ts_str: str) -> str:
    """Convert UTC timestamp string to HH:MM in local timezone."""
    try:
        dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        local = dt.astimezone(LOCAL_TZ)
        return local.strftime("%H:%M")
    except (ValueError, TypeError):
        return ""


def local_date(ts_str: str) -> str:
    """Convert UTC timestamp string to YYYY-MM-DD in local timezone."""
    try:
        dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        local = dt.astimezone(LOCAL_TZ)
        return local.strftime("%Y-%m-%d")
    except (ValueError, TypeError):
        return ""


def local_hour(ts_str: str) -> int:
    """Convert UTC timestamp string to hour (0-23) in local timezone."""
    try:
        dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        local = dt.astimezone(LOCAL_TZ)
        return local.hour
    except (ValueError, TypeError):
        return -1


def local_now() -> datetime:
    """Return current datetime in local timezone."""
    return datetime.now(timezone.utc).astimezone(LOCAL_TZ)


def parse_raw(event: dict) -> dict:
    """Safely parse raw_data from an event dict."""
    raw = event.get("raw_data", "{}")
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return {}
    return raw or {}


def today_str() -> str:
    """Return today's date string in local timezone."""
    return local_now().strftime("%Y-%m-%d")


def utc_range_for_local_date(date_str: str) -> tuple[str, str]:
    """Return UTC ISO range covering a full local day (00:00-23:59)."""
    loc_start = datetime.fromisoformat(f"{date_str}T00:00:00").replace(tzinfo=LOCAL_TZ)
    loc_end = datetime.fromisoformat(f"{date_str}T23:59:59").replace(tzinfo=LOCAL_TZ)
    return loc_start.astimezone(timezone.utc).isoformat(), loc_end.astimezone(timezone.utc).isoformat()


def utc_range_for_local_hour(date_str: str, hour: int) -> tuple[str, str]:
    """Return UTC ISO range covering a full local hour."""
    loc_start = datetime.fromisoformat(f"{date_str}T{hour:02d}:00:00").replace(tzinfo=LOCAL_TZ)
    loc_end = datetime.fromisoformat(f"{date_str}T{hour:02d}:59:59").replace(tzinfo=LOCAL_TZ)
    return loc_start.astimezone(timezone.utc).isoformat(), loc_end.astimezone(timezone.utc).isoformat()
