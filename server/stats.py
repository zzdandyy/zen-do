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


def compute_stats(events: list[dict], prev_step_raw: int = 0) -> dict:
    """Compute aggregated stats from a list of events.

    prev_step_raw: last raw cumulative step reading before this window.
      If this window has only one step reading, uses prev_step_raw as floor
      so cross-boundary steps aren't lost.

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
    last_fg_ts: str = ""  # cap foreground duration at actual event gap
    file_edit_count = 0
    file_edit_times: list[datetime] = []
    desktop_active_times: list[datetime] = []  # desktop activity = user is awake
    browser_urls: dict[str, int] = defaultdict(int)       # domain → seconds
    activity_counts: dict[str, int] = defaultdict(int)
    notification_by_app: dict[str, int] = defaultdict(int)
    notification_samples: dict[str, str] = {}  # app → latest title
    consumption_list: list[dict] = []
    battery_levels: list[float] = []
    battery_temps: list[float] = []

    unlock_times: list[str] = []  # kept for backward compat
    idle_boundaries: list[dict] = []  # {ts, type: "idle_start"|"active_start", source}
    ambient_readings: list[dict] = []  # {ts, light_lux}
    step_readings: list[dict] = []  # {ts, steps}
    step_min: int | None = None
    step_max: int = 0

    prev_wifi_ssid: str | None = None
    wifi_disconnect_time: str | None = None
    location_positions: list[dict] = []

    last_coding_apps = {"code", "idea", "terminal", "iterm", "vim", "nvim", "emacs",
                        "xcode", "android studio", "chrome", "edge", "firefox",
                        "safari", "cursor", "windsurf", "trae",
                        "zed", "helix", "fleet", "pycharm", "sublime",
                        "neovide", "rstudio", "obsidian", "notion", "slack",
                        "discord", "linear", "warp", "alacritty", "kitty",
                        "termius"}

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
            if isinstance(s, (int, float)):
                v = int(s)
                step_readings.append({"ts": ts, "steps": v})
                if step_min is None or v < step_min:
                    step_min = v
                if v > step_max:
                    step_max = v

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
                # Cap at actual gap since last foreground event (prevents
                # UsageStats from counting screen-off time as foreground)
                if last_fg_ts and ts:
                    try:
                        prev_t = datetime.fromisoformat(last_fg_ts.replace("Z", "+00:00"))
                        this_t = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                        gap_s = (this_t - prev_t).total_seconds()
                        if gap_s > 0 and dur > gap_s:
                            dur = gap_s
                    except (ValueError, TypeError):
                        pass
                # Hard cap: max 5 min per event (prevents overnight/sleep overcount)
                if dur > 300:
                    dur = 300
                stats["screen_minutes"] += dur / 60
                foreground_apps[pkg] += int(dur)
                last_fg_ts = ts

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

        # ── Screen on/off → idle boundary tracking ──
        elif event_type == "android.device.screen_off":
            idle_boundaries.append({"ts": ts, "type": "idle_start", "source": "phone_screen"})
        elif event_type == "android.device.screen_on":
            idle_boundaries.append({"ts": ts, "type": "active_start", "source": "phone_screen"})

        # ── Unlock / Lock → idle boundary tracking ──
        elif event_type == "android.device.unlock":
            idle_boundaries.append({"ts": ts, "type": "active_start", "source": "phone_unlock"})
            unlock_times.append(ts)  # backward compat
        elif event_type == "desktop.system.unlock":
            idle_boundaries.append({"ts": ts, "type": "active_start", "source": "desktop"})
        elif event_type == "desktop.system.lock":
            idle_boundaries.append({"ts": ts, "type": "idle_start", "source": "desktop"})

        # ── Ambient light for sleep context ──
        elif event_type == "android.sensor.ambient":
            light = raw.get("light_lux")
            if light is not None:
                ambient_readings.append({"ts": ts, "light_lux": light})

        # ── Desktop coding ──
        elif event_type == "desktop.app.foreground":
            dur = raw.get("duration_s", 0)
            app = (raw.get("app_name", "") or "").lower()
            if isinstance(dur, (int, float)):
                # Hard cap: max 5 min per event (prevents overnight overcount)
                if dur > 300:
                    dur = 300
                stats["desktop_minutes"] += dur / 60
                if any(ca in app for ca in last_coding_apps):
                    stats["coding_minutes"] += dur / 60
            if ts:
                try:
                    desktop_active_times.append(datetime.fromisoformat(ts.replace("Z", "+00:00")))
                except (ValueError, TypeError):
                    pass

        elif event_type in ("desktop.git.commit", "desktop.git.merge"):
            stats["git_commits"] += 1
            if ts:
                try:
                    desktop_active_times.append(datetime.fromisoformat(ts.replace("Z", "+00:00")))
                except (ValueError, TypeError):
                    pass

        # ── File edits (fallback for coding time) ──
        elif event_type == "desktop.file.edit":
            file_edit_count += 1
            if ts:
                try:
                    t = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                    file_edit_times.append(t)
                    desktop_active_times.append(t)
                except (ValueError, TypeError):
                    pass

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
        elif event_type in ("ai.stats.hourly", "ai.summary.daily", "ai.summary.weekly", "ai.summary.monthly"):
            pass

    # ── Post-processing ──

    # Merge desktop time into screen time (screen = phone + desktop)
    stats["screen_minutes"] += stats["desktop_minutes"]

    # Battery
    if battery_levels:
        stats["battery_low"] = round(min(battery_levels), 1)
        stats["battery_high"] = round(max(battery_levels), 1)
    if battery_temps:
        stats["avg_battery_temp"] = round(sum(battery_temps) / len(battery_temps), 1)

    # Sleep & nap: sliding window detection (no hardcoded hour ranges)
    sleep_hours, nap_hours, idle_segments = _detect_idle_periods(
        idle_boundaries, ambient_readings, step_readings, desktop_active_times)
    stats["sleep_hours"] = sleep_hours
    stats["nap_hours"] = nap_hours
    stats["idle_segments"] = idle_segments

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

    # Steps: use delta (max - min) since step counter is cumulative since boot
    if step_min is not None and step_max > step_min:
        stats["steps"] = step_max - step_min
    elif step_min is not None and prev_step_raw and step_max > prev_step_raw:
        # Single reading this hour — use previous hour's last reading as floor
        stats["steps"] = step_max - prev_step_raw

    # Fallback: estimate coding time from file edits when no foreground data
    if stats["coding_minutes"] == 0 and file_edit_count > 0:
        if file_edit_times and len(file_edit_times) >= 2:
            file_edit_times.sort()
            span_min = (file_edit_times[-1] - file_edit_times[0]).total_seconds() / 60
            stats["coding_minutes"] = max(int(span_min), 1)  # at least 1 min, cap at hour limit
        else:
            # Rough estimate: ~2 min per batch
            stats["coding_minutes"] = min(file_edit_count * 2, 60)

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


def _detect_idle_periods(
    idle_boundaries: list[dict],
    ambient_readings: list[dict],
    step_readings: list[dict],
    desktop_active_times: list[datetime] | None = None,
) -> tuple[float, float, list[dict]]:
    """Detect sleep and nap periods from idle→active gaps. No hardcoded hour ranges.

    Uses sliding window: any gap between idle_start (screen_off / system.lock) and
    active_start (screen_on / unlock) is evaluated regardless of time of day.

    Desktop activity (foreground, file.edit, git.commit) during a gap vetoes
    sleep/nap classification — phone screen off but typing at desk = working.

    Classification:
      - > 120 min  → sleep
      - 10-120 min → nap
      - < 10 min   → ignore (quick glance, accidental press)
    """
    if not idle_boundaries:
        return 0.0, 0.0, []

    sorted_events = sorted(idle_boundaries, key=lambda e: e["ts"])

    # Build lookup for ambient light during gaps
    def _avg_light_between(start_dt: datetime, end_dt: datetime) -> float | None:
        readings = []
        for a in ambient_readings:
            try:
                at = datetime.fromisoformat(a["ts"].replace("Z", "+00:00"))
                if start_dt <= at <= end_dt:
                    readings.append(a["light_lux"])
            except (ValueError, TypeError):
                pass
        return sum(readings) / len(readings) if readings else None

    # Check for desktop activity during a gap (phone off but typing = awake)
    def _desktop_active_between(start_dt: datetime, end_dt: datetime) -> bool:
        if not desktop_active_times:
            return False
        # Ignore desktop events within 30s of idle_start — race condition with lock screen /
        # screen off where activity monitor still polls a stale foreground window
        adjusted_start = start_dt + timedelta(seconds=30)
        for dt in desktop_active_times:
            if adjusted_start <= dt <= end_dt:
                return True
        return False

    # Build lookup for step delta during gaps
    def _steps_changed(start_dt: datetime, end_dt: datetime) -> bool:
        first = None
        last = None
        for s in step_readings:
            try:
                st = datetime.fromisoformat(s["ts"].replace("Z", "+00:00"))
                if start_dt <= st <= end_dt:
                    if first is None:
                        first = s["steps"]
                    last = s["steps"]
            except (ValueError, TypeError):
                pass
        if first is not None and last is not None:
            return (last - first) > 20
        return False

    sleep_total = 0.0
    nap_total = 0.0
    segments: list[dict] = []

    i = 0
    while i < len(sorted_events):
        e = sorted_events[i]
        if e["type"] != "idle_start":
            i += 1
            continue

        start_ts = e["ts"]
        end_ts = None
        for j in range(i + 1, len(sorted_events)):
            if sorted_events[j]["type"] == "active_start":
                end_ts = sorted_events[j]["ts"]
                i = j
                break
        else:
            i += 1
            continue

        try:
            start_dt = datetime.fromisoformat(start_ts.replace("Z", "+00:00"))
            end_dt = datetime.fromisoformat(end_ts.replace("Z", "+00:00"))
            gap_minutes = (end_dt - start_dt).total_seconds() / 60
        except (ValueError, TypeError):
            i += 1
            continue

        if gap_minutes < 10:
            i += 1
            continue  # quick glance, not real rest

        # Desktop activity during gap = user is working, not sleeping
        if _desktop_active_between(start_dt, end_dt):
            i += 1
            continue

        # Supporting evidence
        avg_light = _avg_light_between(start_dt, end_dt)
        moved = _steps_changed(start_dt, end_dt)

        # Veto short naps in well-lit environments (> 10 lux = not a sleep environment)
        if avg_light is not None and avg_light > 10 and gap_minutes < 60:
            i += 1
            continue

        # Veto morning gaps before noon: require 30+ min or very low light
        hour = start_dt.astimezone(LOCAL_TZ).hour
        if hour < 12 and gap_minutes < 30:
            i += 1
            continue

        # Confidence
        if avg_light is not None and avg_light < 5 and not moved:
            confidence = "high"
        elif avg_light is not None and avg_light < 10:
            confidence = "medium"
        else:
            confidence = "low"

        start_local = start_dt.astimezone(LOCAL_TZ)
        end_local = end_dt.astimezone(LOCAL_TZ)
        start_label = start_local.strftime("%H:%M")
        end_label = end_local.strftime("%H:%M")
        date_label = start_local.strftime("%Y-%m-%d")

        if gap_minutes >= 120:
            sleep_total += gap_minutes / 60
            segments.append({
                "type": "sleep",
                "date": date_label,
                "start": start_label,
                "end": end_label,
                "duration_minutes": int(gap_minutes),
                "confidence": confidence,
                "avg_light_lux": round(avg_light, 1) if avg_light else None,
                "moved": moved,
            })
        else:
            nap_total += gap_minutes / 60
            segments.append({
                "type": "nap",
                "date": date_label,
                "start": start_label,
                "end": end_label,
                "duration_minutes": int(gap_minutes),
                "confidence": confidence,
                "avg_light_lux": round(avg_light, 1) if avg_light else None,
                "moved": moved,
            })

        i += 1

    return round(sleep_total, 1), round(nap_total, 1), segments
