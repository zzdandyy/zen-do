import asyncio
import json
import logging
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from ai.asr import transcribe_audio
from ai.hourly import HourlyResult, generate_hourly_stats, hourly_result_to_dict
from ai.utils import LOCAL_TZ, local_now, today_str, utc_range_for_local_date, utc_range_for_local_hour
from ai.voice_parser import parse_voice
from config import Config
from hub import WsHub
from models import Message, MsgType, Sender
from pipeline import generate_summary
from preprocessor import EventPreprocessor
from scheduler import Scheduler
from stats import compute_stats
from store import EventStore
from summary_store import SummaryCache

logger = logging.getLogger(__name__)

# Configure logging early so scheduler and other modules can log
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

config = Config.load()
hub = WsHub()
store = EventStore(config.db_path)
scheduler = Scheduler()
summary_cache = SummaryCache(store)
preprocessor = EventPreprocessor()

AUDIO_DIR = Path(config.db_path).parent / "audio"


# ── Scheduled Jobs ──────────────────────────────────────────

async def _hourly_job():
    """Generate ai.stats.hourly for the previous full hour.

    Runs at XX:01 (1 min buffer for late events). At 00:01, chains into
    daily report generation after completing the 23:00 block.
    """
    zone = timezone(timedelta(hours=8))
    now = datetime.now(zone) + timedelta(seconds=5)  # 5s buffer to clear hour boundary
    # Target: the hour that just ended
    target_hour = (now.hour - 1) % 24
    target_date = (now - timedelta(hours=1)).strftime("%Y-%m-%d")

    # Time window for this hour — use target_date to avoid midnight-crossing bug
    # (now.replace(hour=23) at 00:01 would give today 23:00, not yesterday)
    start_utc, end_utc = utc_range_for_local_hour(target_date, target_hour)

    # Check if already generated (e.g. manual backfill ran)
    existing = await store.query_range_all(config.user_id, start_utc, end_utc)
    if any(e.get("event_type") == "ai.stats.hourly" for e in existing):
        logger.info(f"Hourly job: {target_date} H{target_hour:02d} already exists, skipping")
        return

    # Fetch raw events
    raw_events = existing
    total = len(raw_events)

    # Compute sleep stats for empty-block narrative and raw_stats
    from datetime import datetime as dt
    ws = dt.fromisoformat(start_utc.replace("Z", "+00:00"))
    sleep_start = (ws - timedelta(hours=18)).isoformat().replace("+00:00", "Z")
    sleep_end = (ws + timedelta(hours=3)).isoformat().replace("+00:00", "Z")  # +3h to catch unlock after window
    sleep_events = await store.query_range(config.user_id, start=sleep_start, end=sleep_end, limit=5000)
    _sleep = compute_stats(sleep_events) if sleep_events else {}
    empty_sleep_h = _sleep.get("sleep_hours", 0.0)
    empty_nap_h = _sleep.get("nap_hours", 0.0)

    if total == 0:
        logger.info(f"Hourly job: 0 events for {target_date} H{target_hour}, writing empty block")
        # Fetch previous cumulative for continuity
        prev_blocks = await _get_previous_hourly_blocks(target_date, target_hour, count=1)
        prev_cumulative = prev_blocks[-1].get("cumulative", {}) if prev_blocks else {}
        empty_narrative = "睡眠中" if (empty_sleep_h > 0 or empty_nap_h > 0) else ""
        empty = HourlyResult(
            date=target_date, hour=target_hour,
            window_start=start_utc, window_end=end_utc,
            event_count=0, noise_count=0,
            hourly={"steps_delta": 0, "coding_minutes": 0, "git_commits": 0,
                    "notification_count": 0, "spent": 0.0, "screen_minutes": 0,
                    "rest_minutes": empty_sleep_h * 60 + empty_nap_h * 60},
            cumulative=prev_cumulative,
            narrative=empty_narrative, top_apps=[], git_commits=[],
            important_notifications=[], browser_visits=[],
            consumption_items=[], patterns=[],
            raw_stats={"sleep_hours": empty_sleep_h, "nap_hours": empty_nap_h,
                       "idle_segments": _sleep.get("idle_segments", [])},
        )
        empty_data = hourly_result_to_dict(empty)
        msg = Message(
            msg_id=str(uuid.uuid4()),
            msg_type=MsgType.EVENT,
            sender=Sender.SERVER,
            timestamp=datetime.now(timezone.utc).isoformat(),
            payload={
                "event_id": str(uuid.uuid4()),
                "event_type": "ai.stats.hourly",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "raw": empty_data,
            },
        )
        await store.insert(config.user_id, msg)
        logger.info(f"Hourly job: empty block written for {target_date} H{target_hour:02d}")
        return

    # Noise filter
    from preprocessor import EventPreprocessor
    signal, noise_count = preprocessor._filter_noise(raw_events)

    # Fetch previous hourly blocks for context
    prev_blocks = await _get_previous_hourly_blocks(target_date, target_hour, count=2)

    # Sleep stats from extended window (18h back from window_start)
    from datetime import datetime as dt
    ws = dt.fromisoformat(start_utc.replace("Z", "+00:00"))
    sleep_start = (ws - timedelta(hours=18)).isoformat().replace("+00:00", "Z")
    sleep_events = await store.query_range(config.user_id, start=sleep_start, end=end_utc, limit=5000)
    sleep_stats = compute_stats(sleep_events) if sleep_events else None
    # Extract last raw step reading before this hour for cross-boundary correction
    if sleep_stats and sleep_events:
        prev_step_raw = 0
        for e in sorted(sleep_events, key=lambda e: e.get("timestamp", "")):
            if e.get("event_type") == "android.sensor.steps" and e.get("timestamp", "") < start_utc:
                try:
                    raw = e.get("raw_data", "{}")
                    if isinstance(raw, str):
                        raw = json.loads(raw)
                    s = raw.get("cumulative_steps", 0)
                    if isinstance(s, (int, float)):
                        prev_step_raw = int(s)
                except Exception:
                    pass
        sleep_stats["prev_step_raw"] = prev_step_raw

    result = await generate_hourly_stats(
        events=signal,
        hour=target_hour,
        date_str=target_date,
        window_start=start_utc,
        window_end=end_utc,
        prev_blocks=prev_blocks,
        signal_count=total,
        noise_count=noise_count,
        sleep_stats=sleep_stats,
    )

    if result is None:
        logger.error(f"Hourly job failed for {target_date} H{target_hour}")
        return

    # Store as ai.stats.hourly event
    data = hourly_result_to_dict(result)
    msg = Message(
        msg_id=str(uuid.uuid4()),
        msg_type=MsgType.EVENT,
        sender=Sender.SERVER,
        timestamp=datetime.now(timezone.utc).isoformat(),
        payload={
            "event_id": str(uuid.uuid4()),
            "event_type": "ai.stats.hourly",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "raw": data,
        },
    )
    await store.insert(config.user_id, msg)
    logger.info(f"Hourly job done: {target_date} H{target_hour:02d} "
                f"({total} raw, {len(signal)} signal, {noise_count} noise)")

    # Chain: if this was the 23:00 block, trigger daily report
    if target_hour == 23:
        await _daily_job()


async def _daily_job():
    """Daily summary at midnight, reading ai.stats.hourly blocks."""
    zone = timezone(timedelta(hours=8))
    now = datetime.now(zone)
    target_date = (now - timedelta(hours=1)).strftime("%Y-%m-%d") if now.hour < 5 else now.strftime("%Y-%m-%d")
    await generate_summary(store, config.user_id, "daily", target_date, summary_cache)


async def _weekly_job():
    """Weekly summary in the early hours of Monday."""
    zone = timezone(timedelta(hours=8))
    now = datetime.now(zone)
    monday = now - timedelta(days=now.weekday())
    week_label = f"{monday.strftime('%m/%d')}-{(monday + timedelta(days=6)).strftime('%m/%d')}"
    await generate_summary(store, config.user_id, "weekly", week_label, summary_cache)


async def _monthly_job():
    """Monthly summary in the early hours of the 1st."""
    month_label = datetime.now(LOCAL_TZ).strftime("%Y年%m月")
    await generate_summary(store, config.user_id, "monthly", month_label, summary_cache)


async def _interval_job():
    """[DEPRECATED] Replaced by _hourly_job. Kept for transition."""
    pass


async def _get_previous_hourly_blocks(date_str: str, hour: int, count: int = 2) -> list[dict]:
    """Fetch previous ai.stats.hourly blocks for context. Never crosses day boundary."""
    blocks = []
    current_hour = hour
    while len(blocks) < count and current_hour > 0:
        current_hour -= 1

        # Query for this hour (same date only)
        start, end = utc_range_for_local_date(date_str)
        rows = await store.query_range_all(config.user_id, start, end)
        for row in rows:
            if row.get("event_type") == "ai.stats.hourly":
                raw = row.get("raw_data", "{}")
                if isinstance(raw, str):
                    try:
                        raw = json.loads(raw)
                    except Exception:
                        continue
                if raw.get("hour") == current_hour and raw.get("date") == date_str:
                    blocks.insert(0, raw)
                    break

    return blocks


# ── Lifespan ────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    await store.init()
    scheduler.every_interval(minutes=60, fn=_hourly_job, name="hourly-stats")
    scheduler.every_day(hour=0, minute=1, fn=_daily_job, name="daily-summary-midnight")
    scheduler.every_day(hour=12, minute=5, fn=_daily_job, name="daily-summary-noon")
    scheduler.every_day(hour=0, minute=5, fn=_weekly_job,
                        name="weekly-summary", days_of_week=[0])  # Monday only
    scheduler.every_day(hour=0, minute=10, fn=_monthly_job,
                        name="monthly-summary", days_of_month=[1])  # 1st only
    yield
    scheduler.stop()
    await store.close()


app = FastAPI(title="Zendo Server", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


# ─── REST API ────────────────────────────────────────────────

@app.get("/ping")
async def ping():
    return {"status": "ok"}


# ── Events ──────────────────────────────────────────────────

@app.get("/events/{user_id}")
async def get_events(user_id: str, limit: int = 50, cursor: str | None = None, type: str | None = None):
    """Get events with cursor-based pagination. Optional type filter."""
    rows = await store.query(user_id, limit=limit + 1, before=cursor, event_type=type)
    has_more = len(rows) > limit
    if has_more:
        rows = rows[:limit]
    next_cursor = rows[-1]["timestamp"] if has_more else None
    return {"events": rows, "next_cursor": next_cursor}


@app.get("/events/{user_id}/hour")
async def get_events_hour(user_id: str, date: str, hour: int, limit: int = 100):
    """Get raw events for a specific hour (UTC+8)."""
    zone = timezone(timedelta(hours=8))
    beijing_start = datetime.fromisoformat(f"{date}T{hour:02d}:00:00").replace(tzinfo=zone)
    beijing_end = datetime.fromisoformat(f"{date}T{hour:02d}:59:59").replace(tzinfo=zone)
    start = beijing_start.astimezone(timezone.utc).isoformat()
    end = beijing_end.astimezone(timezone.utc).isoformat()
    rows = await store.query_range(user_id, start=start, end=end, limit=limit)
    return {"events": rows, "hour": hour, "date": date}


# ── Stats ───────────────────────────────────────────────────

@app.get("/stats/{user_id}")
async def get_stats(
    user_id: str,
    period: str = "today",
    date: str | None = None,
    with_insights: bool = False,
):
    """Get aggregated stats. Insights served from cache (no on-demand AI)."""
    zone = timezone(timedelta(hours=8))
    local_now = datetime.now(timezone.utc).astimezone(zone)

    if period == "today":
        target_date = local_now.strftime("%Y-%m-%d")
    elif period == "yesterday":
        target_date = (local_now - timedelta(days=1)).strftime("%Y-%m-%d")
    elif period == "date" and date:
        target_date = date
    elif period == "week":
        target_date = local_now.strftime("%Y-%m-%d")
    elif period == "month":
        target_date = local_now.strftime("%Y-%m-%d")
    else:
        return {"error": f"Invalid period: {period}"}, 400

    if period in ("today", "yesterday", "date"):
        start, end = utc_range_for_local_date(target_date)

        if period == "today":
            # 1. Find latest hourly block for real-time cumulative stats
            hourly_rows = await store.query_range_all(user_id, start, end)
            latest_hourly = None
            for row in hourly_rows:
                if row.get("event_type") == "ai.stats.hourly":
                    raw = row.get("raw_data", "{}")
                    if isinstance(raw, str):
                        try:
                            raw = json.loads(raw)
                        except Exception:
                            continue
                    if raw.get("date") == target_date:
                        if latest_hourly is None or raw.get("hour", -1) > latest_hourly.get("hour", -1):
                            latest_hourly = raw

            # 2. Sleep from hourly block with most nap data (not just latest)
            best_sleep_hourly = None
            best_nap = -1.0
            for hour_row in hourly_rows:
                if hour_row.get("event_type") == "ai.stats.hourly":
                    raw_data = hour_row.get("raw_data", "{}")
                    if isinstance(raw_data, str):
                        try: raw_data = json.loads(raw_data)
                        except Exception: continue
                    if raw_data.get("date") == target_date:
                        if latest_hourly is None or raw_data.get("hour", -1) > latest_hourly.get("hour", -1):
                            latest_hourly = raw_data
                        rs = raw_data.get("raw_stats", {})
                        all_segs = rs.get("idle_segments", [])
                        target_segs = [s for s in all_segs if s.get("date", target_date) == target_date]
                        nap = sum(s["duration_minutes"] for s in target_segs if s["type"] == "nap") / 60.0
                        if nap > best_nap:
                            best_nap = nap
                            best_sleep_hourly = raw_data
            sleep_source = best_sleep_hourly or latest_hourly
            if sleep_source:
                rs = sleep_source.get("raw_stats", {})
                all_segs = rs.get("idle_segments", [])
                target_segs = [s for s in all_segs if s.get("date", target_date) == target_date]
                sleep_stats = {
                    "sleep_hours": sum(s["duration_minutes"] for s in target_segs if s["type"] == "sleep") / 60.0,
                    "nap_hours": sum(s["duration_minutes"] for s in target_segs if s["type"] == "nap") / 60.0,
                    "idle_segments": target_segs,
                }
            else:
                # Fallback: no hourly block yet → compute from extended window
                sleep_start = local_now - timedelta(hours=18)
                sleep_start_utc = sleep_start.astimezone(timezone.utc).isoformat()
                sleep_end_utc = local_now.astimezone(timezone.utc).isoformat()
                sleep_events = await store.query_range(user_id, start=sleep_start_utc, end=sleep_end_utc, limit=3000)
                sleep_stats = compute_stats(sleep_events) if sleep_events else {"sleep_hours": 0.0, "nap_hours": 0.0, "idle_segments": []}

            # 3. Merge: cumulative (AI-tracked live) + sleep (from hourly block)
            if latest_hourly and latest_hourly.get("cumulative"):
                cum = latest_hourly["cumulative"]

                # Aggregate consumption_items from all today's hourly blocks (AI-extracted)
                all_consumption: list[dict] = []
                seen = set()
                for row in hourly_rows:
                    if row.get("event_type") == "ai.stats.hourly":
                        r = row.get("raw_data", "{}")
                        if isinstance(r, str):
                            try: r = json.loads(r)
                            except Exception: continue
                        if r.get("date") == target_date:
                            for ci in r.get("consumption_items", []):
                                key = f"{ci.get('item','')}|{ci.get('amount',0)}"
                                if key not in seen:
                                    seen.add(key)
                                    all_consumption.append(ci)

                stats = {
                    "steps": cum.get("steps", 0),
                    "coding_minutes": cum.get("coding_minutes", 0),
                    "git_commits": cum.get("git_commits", 0),
                    "total_spent": cum.get("total_spent", 0.0),
                    "screen_minutes": cum.get("screen_minutes", 0),
                    "desktop_minutes": cum.get("desktop_minutes", 0),
                    "commute_minutes": cum.get("commute_minutes", 0),
                    "notification_count": cum.get("notification_count", 0),
                    # From extended-window compute
                    "sleep_hours": sleep_stats.get("sleep_hours", 0.0),
                    "nap_hours": sleep_stats.get("nap_hours", 0.0),
                    # Supplementary from latest hourly's raw_stats
                    "battery_low": latest_hourly.get("raw_stats", {}).get("battery_low") if latest_hourly.get("raw_stats") else None,
                    "battery_high": latest_hourly.get("raw_stats", {}).get("battery_high") if latest_hourly.get("raw_stats") else None,
                    "avg_battery_temp": latest_hourly.get("raw_stats", {}).get("avg_battery_temp") if latest_hourly.get("raw_stats") else None,
                    "top_apps": latest_hourly.get("raw_stats", {}).get("top_apps") or sleep_stats.get("top_apps", []),
                    "consumption_items": all_consumption,
                    "activity_types": latest_hourly.get("raw_stats", {}).get("activity_types", []),
                    "top_browser_domains": latest_hourly.get("raw_stats", {}).get("top_browser_domains", []),
                    "notification_by_app": latest_hourly.get("raw_stats", {}).get("notification_by_app", []),
                    "idle_segments": sleep_stats.get("idle_segments", []),
                    "date": target_date,
                }
            else:
                # Fallback: no hourly block yet, compute from today + extended sleep
                events = await store.query_range(user_id, start=start, end=end, limit=2000)
                stats = compute_stats(events)
                stats["sleep_hours"] = sleep_stats.get("sleep_hours", 0.0)
                stats["nap_hours"] = sleep_stats.get("nap_hours", 0.0)
                stats["date"] = target_date
        else:
            events = await store.query_range(user_id, start=start, end=end, limit=2000)
            stats = compute_stats(events)
            stats["date"] = target_date

    elif period == "week":
        weekday = local_now.weekday()
        monday = local_now - timedelta(days=weekday)
        week_start = monday.strftime("%Y-%m-%dT00:00:00+08:00")
        events = await store.query_range(user_id, start=week_start, limit=5000)
        stats = compute_stats(events)
        stats["date"] = target_date
        stats["week_start"] = monday.strftime("%Y-%m-%d")

    elif period == "month":
        month_start = local_now.replace(day=1).strftime("%Y-%m-%dT00:00:00+08:00")
        events = await store.query_range(user_id, start=month_start, limit=10000)
        stats = compute_stats(events)
        stats["date"] = target_date
        stats["month_start"] = month_start[:10]

    result = {"period": period, "stats": stats}

    if with_insights:
        insights = summary_cache.get_insights(user_id, target_date)
        if insights is not None:
            result["insights"] = insights

    return result


# ── Overview (compat, backed by SummaryCache) ────────────────

def _fmt_min(m: float) -> str:
    if not m or m <= 0:
        return "—"
    if m >= 60:
        return f"{m/60:.1f}h"
    return f"{m:.0f}m"


def _build_overview_cards(stats: dict) -> list[dict]:
    """Build stat cards from stats dict."""
    return [
        {"key": "steps", "icon": "footprints", "label": "步数", "value": stats.get("steps", 0) or 0, "unit": "步"},
        {"key": "coding_minutes", "icon": "code-2", "label": "编码", "value": _fmt_min(stats.get("coding_minutes", 0)), "unit": ""},
        {"key": "total_spent", "icon": "shopping-cart", "label": "消费", "value": int(stats.get("total_spent", 0) or 0), "unit": "元"},
        {"key": "screen_minutes", "icon": "smartphone", "label": "屏幕", "value": _fmt_min(stats.get("screen_minutes", 0)), "unit": ""},
        {"key": "notification_count", "icon": "bell", "label": "通知", "value": stats.get("notification_count", 0) or 0, "unit": "条"},
        {"key": "sleep_hours", "icon": "moon", "label": "睡眠", "value": round((stats.get("sleep_hours", 0) or 0) + (stats.get("nap_hours", 0) or 0), 1), "unit": "小时"},
    ]


@app.get("/overview/{user_id}")
async def get_overview(user_id: str, date: str | None = None):
    """Returns overview text (from daily cache) + stat cards (real-time for today)."""
    target_date = date or today_str()

    # Text: from daily summary cache (AI-generated, once per day)
    cached = await summary_cache.get(user_id, "daily", target_date)
    overview_text = cached.get("overview") if cached else None

    # Cards: real-time stats for today, cached/fallback for past
    zone = timezone(timedelta(hours=8))
    local_now = datetime.now(timezone.utc).astimezone(zone)
    start, end = utc_range_for_local_date(target_date)
    # Check daily summary cache for sleep (LLM-detected)
    cached_sleep_hours = cached.get("stats", {}).get("sleep_hours", 0.0) if cached else 0.0
    cached_nap_hours = cached.get("stats", {}).get("nap_hours", 0.0) if cached else 0.0

    if target_date == today_str():
        # Today: use hourly cumulative for real-time stats, daily cache for insights
        hourly_rows = await store.query_range_all(user_id, start, end)
        latest_hourly = None
        all_consumption = []
        for row in hourly_rows:
            if row.get("event_type") == "ai.stats.hourly":
                raw = row.get("raw_data", "{}")
                if isinstance(raw, str):
                    try: raw = json.loads(raw)
                    except Exception: continue
                if raw.get("date") == target_date:
                    all_consumption.extend(raw.get("consumption_items", []))
                    if latest_hourly is None or raw.get("hour", -1) > latest_hourly.get("hour", -1):
                        latest_hourly = raw

        if latest_hourly and latest_hourly.get("cumulative"):
            cum = latest_hourly["cumulative"]
            card_stats = {
                "steps": cum.get("steps", 0),
                "coding_minutes": cum.get("coding_minutes", 0),
                "total_spent": cum.get("total_spent", 0.0),
                "screen_minutes": cum.get("screen_minutes", 0),
                "notification_count": cum.get("notification_count", 0),
                "sleep_hours": cached_sleep_hours,
                "nap_hours": cached_nap_hours,
                "consumption_items": all_consumption,
            }
        else:
            card_stats = {"steps": 0, "coding_minutes": 0, "total_spent": 0.0,
                          "screen_minutes": 0, "notification_count": 0, "sleep_hours": 0.0}
        insights = cached.get("insights", []) if cached else []
    else:
        # Past dates: prefer daily cache, fallback to hourly cumulative
        card_stats = cached.get("stats", {}) if cached else {}
        insights = cached.get("insights", []) if cached else []

        if not card_stats:
            # Fallback: aggregate from hourly blocks (no sleep — wait for daily summary)
            hourly_rows = await store.query_range_all(user_id, start, end)
            latest_hourly = None
            all_consumption = []
            for row in hourly_rows:
                if row.get("event_type") == "ai.stats.hourly":
                    raw = row.get("raw_data", "{}")
                    if isinstance(raw, str):
                        try: raw = json.loads(raw)
                        except Exception: continue
                    if raw.get("date") == target_date:
                        all_consumption.extend(raw.get("consumption_items", []))
                        if latest_hourly is None or raw.get("hour", -1) > latest_hourly.get("hour", -1):
                            latest_hourly = raw
            if latest_hourly and latest_hourly.get("cumulative"):
                cum = latest_hourly["cumulative"]
                card_stats = {
                    "steps": cum.get("steps", 0),
                    "coding_minutes": cum.get("coding_minutes", 0),
                    "total_spent": cum.get("total_spent", 0.0),
                    "screen_minutes": cum.get("screen_minutes", 0),
                    "notification_count": cum.get("notification_count", 0),
                    "sleep_hours": cached_sleep_hours,
                    "nap_hours": cached_nap_hours,
                    "consumption_items": all_consumption,
                }
            else:
                card_stats = {"steps": 0, "coding_minutes": 0, "total_spent": 0.0,
                              "screen_minutes": 0, "notification_count": 0, "sleep_hours": 0.0}

    return {
        "date": target_date,
        "text": overview_text,
        "cards": _build_overview_cards(card_stats),
        "stats": card_stats,
        "insights": insights,
    }


# ── Hourly Stats ─────────────────────────────────────────────

@app.get("/hourly/{user_id}")
async def get_hourly(user_id: str, date: str | None = None):
    """Get hourly stats for a date. Returns all ai.stats.hourly blocks.

    Each block contains: narrative, hourly/cumulative stats, git commits,
    important notifications, browser visits, consumption items, patterns.
    """
    target_date = date or today_str()
    start, end = utc_range_for_local_date(target_date)
    rows = await store.query_range_all(user_id, start, end)

    blocks = []
    for row in rows:
        if row.get("event_type") != "ai.stats.hourly":
            continue
        raw = row.get("raw_data", "{}")
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except Exception:
                continue
        if raw.get("date") == target_date:
            blocks.append(raw)

    blocks.sort(key=lambda b: b.get("hour", 0))
    return {"date": target_date, "blocks": blocks, "count": len(blocks)}


# ── Unified Summary endpoints ────────────────────────────────

@app.get("/summary/{user_id}/{period}")
async def get_summary(user_id: str, period: str, date: str | None = None):
    """Get a cached summary for a period. Never calls AI on demand.

    period: "daily" | "weekly" | "monthly" | "interval"
    date: YYYY-MM-DD for daily, week label for weekly, month label for monthly
    """
    target = date or today_str()
    result = await summary_cache.get(user_id, period, target)
    if result:
        return result
    return {"period": period, "date": target, "found": False}


@app.post("/summary/{user_id}/{period}/{date}")
async def trigger_summary(user_id: str, period: str, date: str):
    """Manually trigger summary generation for any period.

    period: "daily" | "weekly" | "monthly" | "interval"
    date: identifier for the period
    """
    try:
        result = await generate_summary(store, user_id, period, date, summary_cache)
    except RuntimeError as e:
        return {"error": str(e), "hint": "Set ANTHROPIC_API_KEY or ai.api_key in config.yaml"}

    if result is None:
        return {"error": "No events found for this period", "period": period, "date": date}

    return result


# Backward compat: POST /summary/{user_id}/{date} (no period in path)
@app.post("/summary/{user_id}/{date}")
async def trigger_summary_daily(user_id: str, date: str):
    """[Backward compat] Trigger daily summary. Use /summary/{user_id}/daily/{date} instead."""
    return await trigger_summary(user_id, "daily", date)


# ── Voice / Audio ────────────────────────────────────────────

@app.post("/parse-voice/{user_id}")
async def trigger_voice_parse(user_id: str, event_id: str):
    """Manually trigger voice parsing for an existing voice event."""
    rows = await store.query(user_id, limit=1000)
    voice_event = None
    for e in rows:
        if e["id"] == event_id:
            voice_event = e
            break

    if not voice_event:
        return {"error": "event not found"}

    transcript = json.loads(voice_event["raw_data"]).get("transcript", "")
    if not transcript:
        return {"error": "no transcript in event"}

    try:
        result = await parse_voice(transcript)
    except RuntimeError as e:
        return {"error": str(e), "hint": "Set ANTHROPIC_API_KEY or ai.api_key in config.yaml"}
    await _store_parsed_results(user_id, event_id, result, transcript)

    return {"event_id": event_id, "parsed": result}


@app.post("/audio/{user_id}")
async def upload_audio(user_id: str, file: UploadFile):
    """Receive audio file from Android."""
    if not file.filename:
        return {"error": "no file"}, 400

    ext = Path(file.filename).suffix or ".aac"
    audio_id = str(uuid.uuid4())
    filename = f"{audio_id}{ext}"
    filepath = AUDIO_DIR / filename

    content = await file.read()
    filepath.write_bytes(content)

    audio_url = f"/audio/{user_id}/{filename}"
    logger.info(f"Audio saved: {filepath} ({len(content)} bytes)")

    return {"audio_id": audio_id, "audio_url": audio_url, "size_bytes": len(content)}


@app.get("/audio/{user_id}/{filename}")
async def serve_audio(user_id: str, filename: str):
    """Serve stored audio files."""
    from fastapi.responses import FileResponse
    filepath = AUDIO_DIR / filename
    if not filepath.exists():
        return {"error": "not found"}, 404
    return FileResponse(filepath, media_type="audio/aac")


# ── Delete events ──────────────────────────────────────────

@app.delete("/events/{user_id}")
async def delete_events(
    user_id: str,
    event_type: str,
    date: str,
    hour: int | None = None,
):
    """Delete AI-generated events for regeneration.

    - event_type: ai.stats.hourly | ai.summary.daily
    - date: YYYY-MM-DD
    - hour: 0-23 (optional, only for ai.stats.hourly)
    """
    where = "user_id = ? AND event_type = ? AND json_extract(raw_data, '$.date') = ?"
    params: list = [user_id, event_type, date]

    if hour is not None:
        where += " AND json_extract(raw_data, '$.hour') = ?"
        params.append(hour)

    sql = f"DELETE FROM events WHERE {where}"
    result = await store.db.execute(sql, params)
    await store.db.commit()
    deleted = result.rowcount

    # Invalidate cache if daily summary was deleted
    if event_type == "ai.summary.daily":
        summary_cache.invalidate("daily", date)

    return {"deleted": deleted, "event_type": event_type, "date": date, "hour": hour}


# ── WebSocket ────────────────────────────────────────────────

@app.websocket("/ws/{user_id}/{device_type}")
async def ws_endpoint(websocket: WebSocket, user_id: str, device_type: str):
    if device_type not in ("mobile", "desktop"):
        await websocket.close(code=4000, reason="invalid device_type")
        return

    await hub.connect(user_id, device_type, websocket)

    try:
        while True:
            raw = await websocket.receive_text()
            msg = Message.model_validate_json(raw)

            if msg.msg_type == MsgType.EVENT:
                event_id = await store.insert(user_id, msg)
                ack = Message.create(MsgType.ACK, Sender.SERVER, {"ack_msg_id": msg.msg_id})
                await websocket.send_text(ack.model_dump_json())

                event_type = msg.payload.get("event_type", "")
                event_raw = msg.payload.get("raw", {})

                if event_type == "mobile.voice":
                    transcript = event_raw.get("transcript", "")
                    audio_url = event_raw.get("audio_url", "")
                    if transcript:
                        asyncio.create_task(_handle_user_input(user_id, event_id, transcript))
                    elif audio_url:
                        asyncio.create_task(_handle_audio_parse(user_id, event_id, audio_url))

                elif event_type == "mobile.text":
                    text = event_raw.get("text", "")
                    if text:
                        asyncio.create_task(_handle_user_input(user_id, event_id, text))

            elif msg.msg_type == MsgType.COMMAND:
                await store.insert(user_id, msg)
                relayed = await hub.relay_to_desktop(user_id, msg.model_dump())
                ack = Message.create(
                    MsgType.ACK, Sender.SERVER,
                    {"ack_msg_id": msg.msg_id, "relayed": relayed},
                )
                await websocket.send_text(ack.model_dump())

            elif msg.msg_type == MsgType.COMMAND_RESULT:
                await store.insert(user_id, msg)
                await hub.relay_to_mobile(user_id, msg.model_dump())

            elif msg.msg_type == MsgType.HEARTBEAT:
                ack = Message.create(MsgType.ACK, Sender.SERVER, {"ack_msg_id": msg.msg_id})
                await websocket.send_text(ack.model_dump())

    except WebSocketDisconnect:
        await hub.disconnect(user_id, device_type)


# ── AI pipeline helpers ──────────────────────────────────────

async def _handle_user_input(user_id: str, event_id: str, text: str):
    """Parse user input (voice transcript or typed text) and store results."""
    try:
        result = await parse_voice(text)
        await _store_parsed_results(user_id, event_id, result, text)
    except Exception as e:
        logger.error(f"Parse failed for {event_id}: {e}")


async def _handle_audio_parse(user_id: str, event_id: str, audio_url: str):
    """Run ASR on uploaded audio, then parse the transcript."""
    audio_path = AUDIO_DIR / Path(audio_url).name
    if not audio_path.exists():
        logger.error(f"Audio file not found: {audio_path}")
        return

    try:
        transcript = await transcribe_audio(str(audio_path))
        logger.info(f"ASR complete: {len(transcript)} chars")
        await _handle_user_input(user_id, event_id, transcript)
    except Exception as e:
        logger.error(f"Audio parse failed for {event_id}: {e}")


async def _store_parsed_results(user_id: str, voice_event_id: str, result: dict, transcript: str):
    """Store AI parsed results as ai.parsed events and relay commands to desktop."""

    for todo in result.get("todos", []):
        await _emit_parsed(user_id, voice_event_id, "todo", {
            "title": todo.get("title", ""),
            "note": todo.get("note", ""),
            "deadline": todo.get("deadline"),
        })

    for c in result.get("consumptions", []):
        await _emit_parsed(user_id, voice_event_id, "consumption", {
            "item": c.get("item", ""),
            "amount": c.get("amount"),
            "category": c.get("category", "other"),
        })

    for note in result.get("notes", []):
        await _emit_parsed(user_id, voice_event_id, "note", {
            "content": note.get("content", ""),
        })

    for cmd in result.get("commands", []):
        action = cmd.get("action", "")
        target = cmd.get("target", "")
        await _emit_parsed(user_id, voice_event_id, "command", {
            "action": action,
            "target": target,
        })
        command_msg = Message.create(
            MsgType.COMMAND, Sender.SERVER,
            {
                "command_id": str(uuid.uuid4()),
                "action": action,
                "target": target,
                "source": "voice",
                "confirm_required": False,
            },
        )
        relayed = await hub.relay_to_desktop(user_id, command_msg.model_dump())
        logger.info(f"Command relayed: {action} → desktop ({relayed})")


async def _emit_parsed(user_id: str, voice_event_id: str, result_type: str, data: dict):
    """Emit an ai.parsed event to the store."""
    parsed_msg = Message(
        msg_id=str(uuid.uuid4()),
        msg_type=MsgType.EVENT,
        sender=Sender.SERVER,
        timestamp=datetime.now(timezone.utc).isoformat(),
        payload={
            "event_id": str(uuid.uuid4()),
            "event_type": "ai.parsed",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "raw": {
                "source_event_id": voice_event_id,
                "result_type": result_type,
                "data": data,
            },
        },
    )
    await store.insert(user_id, parsed_msg)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host=config.host, port=config.port)
