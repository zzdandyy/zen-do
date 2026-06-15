"""Compute aggregated statistics from raw events."""

import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone, date

LOCAL_TZ = timezone(timedelta(hours=8))


def _local_date(ts: str) -> str:
    """Convert UTC timestamp → YYYY-MM-DD in local timezone."""
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt.astimezone(LOCAL_TZ).strftime("%Y-%m-%d")
    except (ValueError, TypeError):
        return ""


def _local_hour(ts: str) -> int:
    """Convert UTC timestamp → hour (0-23) in local timezone."""
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt.astimezone(LOCAL_TZ).hour
    except (ValueError, TypeError):
        return -1


def compute_stats(events: list[dict]) -> dict:
    """Compute aggregated stats from a list of events.

    Returns a dict with keys:
      steps, coding_minutes, git_commits, total_spent, screen_minutes,
      desktop_minutes, commute_minutes, notification_count,
      battery_low, battery_high, avg_battery_temp,
      sleep_hours, nap_hours, top_apps, consumption_items,
      activity_types, top_browser_domains
    """
    stats = {
        "steps": 0,
        "coding_minutes": 0,
        "git_commits": 0,
        "total_spent": 0.0,
        "screen_minutes": 0,
        "desktop_minutes": 0,
        "commute_minutes": 0,
        "notification_count": 0,
        "battery_low": None,
        "battery_high": None,
        "avg_battery_temp": None,
        "sleep_hours": 0.0,
        "nap_hours": 0.0,
        "top_apps": [],
        "consumption_items": [],
        "activity_types": [],
        "top_browser_domains": [],
        "notification_by_app": [],
    }

    # Intermediate accumulators
    foreground_apps: dict[str, int] = defaultdict(int)  # package_name → seconds
    browser_urls: dict[str, int] = defaultdict(int)       # domain → seconds
    activity_counts: dict[str, int] = defaultdict(int)
    notification_by_app: dict[str, int] = defaultdict(int)
    notification_samples: dict[str, str] = {}  # app → latest title
    consumption_list: list[dict] = []
    battery_levels: list[float] = []
    battery_temps: list[float] = []

    unlock_times: list[str] = []  # local timestamps
    lock_times: list[str] = []
    desktop_unlock_times: list[str] = []
    desktop_lock_times: list[str] = []
    screen_on_events: list[dict] = []

    prev_wifi_ssid: str | None = None
    wifi_disconnect_time: str | None = None
    location_positions: list[dict] = []

    last_coding_apps = {"code", "idea", "terminal", "iterm", "vim", "nvim", "emacs",
                        "xcode", "android studio", "chrome", "edge", "firefox",
                        "safari", "cursor", "windsurf", "trae",
                        "zed", "helix", "fleet", "pycharm", "sublime",
                        "neovide", "rstudio", "obsidian", "notion", "slack",
                        "discord", "linear", "warp", "alacritty", "kitty"}

    for e in events:
        raw = e.get("raw_data", "{}")
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                raw = {}
        event_type = e.get("event_type", "")
        ts = e.get("timestamp", "")

        # ── Steps ──
        if event_type == "android.sensor.steps":
            s = raw.get("cumulative_steps", 0)
            if isinstance(s, (int, float)) and s > stats["steps"]:
                stats["steps"] = int(s)

        # ── Activity type ──
        elif event_type == "android.sensor.activity":
            atype = raw.get("type", "")
            if atype:
                activity_counts[atype] += 1

        # ── Foreground apps → screen time ──
        elif event_type == "android.usage.foreground":
            dur = raw.get("previous_duration_s", 0)
            pkg = raw.get("package_name", "") or raw.get("previous_package", "")
            if isinstance(dur, (int, float)) and dur > 0:
                stats["screen_minutes"] += dur / 60
                foreground_apps[pkg] += int(dur)

        # ── Notifications ──
        elif event_type == "android.notification.posted":
            stats["notification_count"] += 1
            app_name = raw.get("app_name", "") or raw.get("package_name", "") or "unknown"
            notification_by_app[app_name] += 1
            title = raw.get("title", "") or raw.get("text", "") or ""
            if app_name not in notification_samples and title:
                notification_samples[app_name] = title[:50]

        # ── Battery ──
        elif event_type == "android.device.battery":
            level = raw.get("level")
            temp = raw.get("temperature_celsius")
            if isinstance(level, (int, float)):
                pct = level if level > 1 else level * 100  # normalize 0.0-1.0 → 0-100
                battery_levels.append(pct)
            if isinstance(temp, (int, float)):
                battery_temps.append(temp)

        # ── Screen on/off for screen time estimation ──
        elif event_type == "android.device.screen_on":
            screen_on_events.append({"ts": ts, "type": "on"})
        elif event_type == "android.device.screen_off":
            screen_on_events.append({"ts": ts, "type": "off"})

        # ── Unlock / Lock for sleep detection ──
        elif event_type == "android.device.unlock":
            unlock_times.append(ts)
        elif event_type == "desktop.system.unlock":
            desktop_unlock_times.append(ts)
        elif event_type == "desktop.system.lock":
            desktop_lock_times.append(ts)

        # ── Desktop coding ──
        elif event_type == "desktop.app.foreground":
            dur = raw.get("duration_s", 0)
            app = (raw.get("app_name", "") or "").lower()
            if isinstance(dur, (int, float)):
                stats["desktop_minutes"] += dur / 60
                if any(ca in app for ca in last_coding_apps):
                    stats["coding_minutes"] += dur / 60

        elif event_type in ("desktop.git.commit", "desktop.git.merge"):
            stats["git_commits"] += 1

        # ── Browser visits ──
        elif event_type == "desktop.browser.visit":
            dur_ms = raw.get("duration_ms", 0)
            url = raw.get("url", "") or ""
            if isinstance(dur_ms, (int, float)) and dur_ms > 0:
                domain = _extract_domain(url)
                if domain:
                    browser_urls[domain] += int(dur_ms)

        # ── Consumption ──
        elif event_type == "ai.parsed":
            t = raw.get("result_type", "")
            d = raw.get("data", {})
            if t == "consumption":
                amount = d.get("amount")
                item = d.get("item", "")
                cat = d.get("category", "other")
                if isinstance(amount, (int, float)):
                    stats["total_spent"] += amount
                consumption_list.append({"item": item, "amount": amount, "category": cat})

        # ── WiFi for commute detection ──
        elif event_type == "android.network.wifi_disconnected":
            wifi_disconnect_time = ts
        elif event_type == "android.network.wifi_connected":
            if wifi_disconnect_time:
                ssid = raw.get("ssid", "")
                # If reconnected to a different network, that's a commute segment
                _ = ssid  # track for future use
                wifi_disconnect_time = None

        # ── Location for commute detection ──
        elif event_type == "android.location.position":
            lat = raw.get("lat")
            lng = raw.get("lng")
            if lat is not None and lng is not None and raw.get("is_moving"):
                location_positions.append({"ts": ts, "lat": lat, "lng": lng})

        # ── AI summary (skip for stats) ──
        elif event_type in ("ai.summary.daily", "ai.summary.interval", "ai.summary.weekly", "ai.summary.monthly", "ai.insight"):
            pass

    # ── Post-processing ──

    # Battery
    if battery_levels:
        stats["battery_low"] = round(min(battery_levels), 1)
        stats["battery_high"] = round(max(battery_levels), 1)
    if battery_temps:
        stats["avg_battery_temp"] = round(sum(battery_temps) / len(battery_temps), 1)

    # Sleep: find longest gap between consecutive lock→unlock in 0-6h range
    stats["sleep_hours"] = _estimate_sleep(unlock_times, desktop_lock_times)

    # Nap: find gaps between 12-15h local, 10min-2h range
    stats["nap_hours"] = _estimate_nap(desktop_lock_times, desktop_unlock_times)

    # Top apps by duration
    stats["top_apps"] = sorted(
        [{"name": pkg, "minutes": round(s / 60, 1)} for pkg, s in foreground_apps.items()],
        key=lambda x: x["minutes"], reverse=True
    )[:5]

    # Top browser domains by duration
    stats["top_browser_domains"] = sorted(
        [{"domain": d, "minutes": round(ms / 60000, 1)} for d, ms in browser_urls.items()],
        key=lambda x: x["minutes"], reverse=True
    )[:5]

    # Notifications by app
    stats["notification_by_app"] = sorted(
        [{"app": app, "count": count, "sample": notification_samples.get(app, "")}
         for app, count in notification_by_app.items()],
        key=lambda x: x["count"], reverse=True
    )

    # Activity types
    stats["activity_types"] = sorted(
        [{"type": t, "count": c} for t, c in activity_counts.items()],
        key=lambda x: x["count"], reverse=True
    )

    # Consumption
    stats["consumption_items"] = consumption_list

    # Commute: if we have moving locations + wifi changes
    if len(location_positions) > 2:
        first_move = location_positions[0]
        last_move = location_positions[-1]
        try:
            t1 = datetime.fromisoformat(first_move["ts"].replace("Z", "+00:00"))
            t2 = datetime.fromisoformat(last_move["ts"].replace("Z", "+00:00"))
            diff = (t2 - t1).total_seconds()
            if 300 < diff < 7200:  # 5min-2h
                stats["commute_minutes"] = round(diff / 60)
        except (ValueError, TypeError):
            pass

    return stats


def _extract_domain(url: str) -> str:
    """Extract domain from a URL."""
    try:
        from urllib.parse import urlparse
        parsed = urlparse(url)
        host = parsed.hostname or parsed.netloc or ""
        # Remove www. prefix
        if host.startswith("www."):
            host = host[4:]
        return host
    except Exception:
        return ""


def _estimate_sleep(unlock_times: list[str], desktop_lock_times: list[str]) -> float:
    """Estimate sleep hours from first unlock of the day vs last lock previous night."""
    if not unlock_times:
        return 0.0
    try:
        # Sort unlocks, find the earliest after 4am local
        morning_unlocks = []
        for ts in unlock_times:
            h = _local_hour(ts)
            if 4 <= h <= 10:
                morning_unlocks.append(ts)
        if not morning_unlocks:
            return 0.0

        earliest = min(morning_unlocks)
        wake_dt = datetime.fromisoformat(earliest.replace("Z", "+00:00")).astimezone(LOCAL_TZ)

        # Find last lock before wake time, within 12h
        latest_lock = None
        for ts in desktop_lock_times:
            lock_dt = datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(LOCAL_TZ)
            gap = (wake_dt - lock_dt).total_seconds()
            if 0 < gap < 43200:  # within 12h
                if latest_lock is None or lock_dt > latest_lock:
                    latest_lock = lock_dt

        if latest_lock:
            return round((wake_dt - latest_lock).total_seconds() / 3600, 1)
    except (ValueError, TypeError):
        pass
    return 0.0


def _estimate_nap(lock_times: list[str], unlock_times: list[str]) -> float:
    """Estimate nap from gaps between lock→unlock during 12-15h local, 10min-2h."""
    if not lock_times or not unlock_times:
        return 0.0
    total_nap = 0.0
    try:
        sorted_lock = sorted(lock_times)
        for lt in sorted_lock:
            h = _local_hour(lt)
            if 12 <= h <= 15:
                lock_dt = datetime.fromisoformat(lt.replace("Z", "+00:00"))
                # Find the closest unlock after this lock
                for ut in sorted(unlock_times):
                    unlock_dt = datetime.fromisoformat(ut.replace("Z", "+00:00"))
                    gap = (unlock_dt - lock_dt).total_seconds()
                    if 600 < gap < 7200:  # 10min-2h
                        total_nap += gap / 3600
                        break
    except (ValueError, TypeError):
        pass
    return round(total_nap, 1)
