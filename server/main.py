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
from ai.client import call_llm, FAST_MODEL
from ai.insights import generate_insights
from ai.summarizer import (
    generate_daily_summary,
    generate_interval_summary,
    generate_weekly_summary,
    generate_monthly_summary,
)
from ai.voice_parser import parse_voice
from config import Config
from hub import WsHub
from models import Message, MsgType, Sender
from scheduler import Scheduler
from stats import compute_stats
from store import EventStore

logger = logging.getLogger(__name__)

config = Config.load()
hub = WsHub()
store = EventStore(config.db_path)
scheduler = Scheduler()

AUDIO_DIR = Path(config.db_path).parent / "audio"


async def _daily_summary_job():
    """Auto-generate daily summary at midnight for the day that just ended."""
    now = datetime.now()
    if now.hour == 0 and now.minute < 5:
        yesterday = now - timedelta(days=1)
        today = yesterday.strftime("%Y-%m-%d")
    else:
        today = now.strftime("%Y-%m-%d")

    all_events = await store.query(config.user_id, limit=2000)
    day_events = [e for e in all_events if (e["timestamp"] or "").startswith(today)]

    if len(day_events) < 3:
        logger.info(f"Daily summary skipped: only {len(day_events)} events today")
        return

    try:
        summary = await generate_daily_summary(day_events)
    except Exception as e:
        logger.error(f"Daily summary failed: {e}")
        return

    # Also generate overview (short stats-based summary)
    overview_text = None
    try:
        day_start = f"{today}T00:00:00+08:00"
        day_end = f"{today}T23:59:59+08:00"
        day_evts = await store.query_range(config.user_id, start=day_start, end=day_end, limit=2000)
        today_stats = compute_stats(day_evts)
        yest_date_str = (datetime.fromisoformat(today) - timedelta(days=1)).strftime("%Y-%m-%d")
        yest_start = f"{yest_date_str}T00:00:00+08:00"
        yest_end = f"{yest_date_str}T23:59:59+08:00"
        yest_evts = await store.query_range(config.user_id, start=yest_start, end=yest_end, limit=2000)
        yest_stats = compute_stats(yest_evts)

        lines = [f"{k}: {v}" for k, v in [
            ("步数", f"{today_stats.get('steps', 0)} 步"), ("编码", f"{today_stats.get('coding_minutes', 0):.0f} 分钟"),
            ("消费", f"¥{today_stats.get('total_spent', 0):.0f}"), ("屏幕时间", f"{today_stats.get('screen_minutes', 0):.0f} 分钟"),
            ("通知", f"{today_stats.get('notification_count', 0)} 条"), ("睡眠", f"{today_stats.get('sleep_hours', 0):.1f} 小时"),
        ]]
        ylines = [f"{k}: {v}" for k, v in [
            ("步数", f"{yest_stats.get('steps', 0)} 步"), ("编码", f"{yest_stats.get('coding_minutes', 0):.0f} 分钟"),
            ("消费", f"¥{yest_stats.get('total_spent', 0):.0f}"), ("屏幕时间", f"{yest_stats.get('screen_minutes', 0):.0f} 分钟"),
            ("通知", f"{yest_stats.get('notification_count', 0)} 条"), ("睡眠", f"{yest_stats.get('sleep_hours', 0):.1f} 小时"),
        ]]
        prompt = f"用2-3句温暖中文总结今天({today}) vs 昨天({yest_date_str})的概况。\n今天:\n" + "\n".join(lines) + "\n\n昨天:\n" + "\n".join(ylines)
        overview_text = await call_llm(prompt, model=FAST_MODEL, max_tokens=200)
    except Exception as e:
        logger.warning(f"Overview generation failed: {e}")

    summary_msg = Message(
        msg_id=str(uuid.uuid4()),
        msg_type=MsgType.EVENT,
        sender=Sender.SERVER,
        timestamp=datetime.now(timezone.utc).isoformat(),
        payload={
            "event_id": str(uuid.uuid4()),
            "event_type": "ai.summary.daily",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "raw": {"date": today, "summary": summary, "overview": overview_text, "event_count": len(day_events),
                     "stats": {k: today_stats[k] for k in ["steps","coding_minutes","total_spent","screen_minutes","notification_count","sleep_hours"]},
                     "yest_stats": {k: yest_stats[k] for k in ["steps","coding_minutes","total_spent","screen_minutes","notification_count","sleep_hours"]}},
        },
    )
    await store.insert(config.user_id, summary_msg)
    _overview_cache.pop(today, None)
    logger.info(f"Daily summary generated ({len(day_events)} events, {len(summary)} chars)")

    # Generate insights after daily summary
    try:
        day_start = f"{today}T00:00:00+08:00"
        day_end = f"{today}T23:59:59+08:00"
        day_evts = await store.query_range(config.user_id, start=day_start, end=day_end, limit=2000)
        today_stats = compute_stats(day_evts)

        yest_date = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
        yest_start = f"{yest_date}T00:00:00+08:00"
        yest_end = f"{yest_date}T23:59:59+08:00"
        yest_evts = await store.query_range(config.user_id, start=yest_start, end=yest_end, limit=2000)
        yest_stats = compute_stats(yest_evts)

        insights = await generate_insights(today_stats, yest_stats)
        if insights:
            _insights_cache[today] = insights
            insight_msg = Message(
                msg_id=str(uuid.uuid4()),
                msg_type=MsgType.EVENT,
                sender=Sender.SERVER,
                timestamp=datetime.now(timezone.utc).isoformat(),
                payload={
                    "event_id": str(uuid.uuid4()),
                    "event_type": "ai.insight",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "raw": {"date": today, "insights": insights},
                },
            )
            await store.insert(config.user_id, insight_msg)
            logger.info(f"Daily insights generated ({len(insights)} items)")
    except Exception as e:
        logger.error(f"Daily insights failed: {e}")


async def _weekly_summary_job():
    """Auto-generate weekly summary every Monday at 00:05."""
    zone = timezone(timedelta(hours=8))
    now = datetime.now(zone)
    monday = now - timedelta(days=now.weekday())
    week_label = f"{monday.strftime('%m/%d')}-{(monday + timedelta(days=6)).strftime('%m/%d')}"

    # Collect daily summaries from this week
    summaries = []
    for i in range(7):
        day = (monday + timedelta(days=i)).strftime("%Y-%m-%d")
        day_start = f"{day}T00:00:00+08:00"
        day_end = f"{day}T23:59:59+08:00"
        day_evts = await store.query_range(config.user_id, start=day_start, end=day_end, limit=100)
        # Find daily summary event for this day
        for e in day_evts:
            if e.get("event_type") == "ai.summary.daily":
                raw = json.loads(e.get("raw_data", "{}")) if isinstance(e.get("raw_data"), str) else e.get("raw_data", {})
                summaries.append(raw.get("summary", ""))
                break

    if len(summaries) < 2:
        logger.info(f"Weekly summary skipped: only {len(summaries)} days with summaries")
        return

    try:
        summary = await generate_weekly_summary(summaries, week_label)
    except Exception as e:
        logger.error(f"Weekly summary failed: {e}")
        return

    week_msg = Message(
        msg_id=str(uuid.uuid4()),
        msg_type=MsgType.EVENT,
        sender=Sender.SERVER,
        timestamp=datetime.now(timezone.utc).isoformat(),
        payload={
            "event_id": str(uuid.uuid4()),
            "event_type": "ai.summary.weekly",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "raw": {"week": week_label, "summary": summary, "days_covered": len(summaries)},
        },
    )
    await store.insert(config.user_id, week_msg)
    logger.info(f"Weekly summary generated ({len(summaries)} days, {len(summary)} chars)")


async def _monthly_summary_job():
    """Auto-generate monthly summary on the 1st of each month at 00:10."""
    zone = timezone(timedelta(hours=8))
    now = datetime.now(zone)
    first_day = now.replace(day=1)
    month_label = now.strftime("%Y年%m月")

    # Collect weekly summaries from this month
    summaries = []
    month_start = first_day.strftime("%Y-%m-%dT00:00:00+08:00")
    all_evts = await store.query_range(config.user_id, start=month_start, limit=500)
    for e in all_evts:
        if e.get("event_type") == "ai.summary.weekly":
            raw = json.loads(e.get("raw_data", "{}")) if isinstance(e.get("raw_data"), str) else e.get("raw_data", {})
            summaries.append(raw.get("summary", ""))

    if len(summaries) < 1:
        logger.info("Monthly summary skipped: no weekly summaries")
        return

    try:
        summary = await generate_monthly_summary(summaries, month_label)
    except Exception as e:
        logger.error(f"Monthly summary failed: {e}")
        return

    month_msg = Message(
        msg_id=str(uuid.uuid4()),
        msg_type=MsgType.EVENT,
        sender=Sender.SERVER,
        timestamp=datetime.now(timezone.utc).isoformat(),
        payload={
            "event_id": str(uuid.uuid4()),
            "event_type": "ai.summary.monthly",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "raw": {"month": month_label, "summary": summary, "weeks_covered": len(summaries)},
        },
    )
    await store.insert(config.user_id, month_msg)
    logger.info(f"Monthly summary generated ({len(summaries)} weeks, {len(summary)} chars)")


async def _interval_summary_job():
    """Auto-generate a brief summary of the last hour of events."""
    now = datetime.now(timezone.utc)
    window_start = (now - timedelta(hours=1)).isoformat()

    window_events = await store.query_range(
        config.user_id, start=window_start, end=now.isoformat(), limit=500
    )

    if len(window_events) < 2:
        logger.info(f"Interval summary skipped: only {len(window_events)} events in window")
        return

    try:
        summary = await generate_interval_summary(window_events)
    except Exception as e:
        logger.error(f"Interval summary failed: {e}")
        return

    summary_msg = Message(
        msg_id=str(uuid.uuid4()),
        msg_type=MsgType.EVENT,
        sender=Sender.SERVER,
        timestamp=now.isoformat(),
        payload={
            "event_id": str(uuid.uuid4()),
            "event_type": "ai.summary.interval",
            "timestamp": now.isoformat(),
            "raw": {
                "window_start": window_start,
                "window_end": now.isoformat(),
                "summary": summary,
                "event_count": len(window_events),
            },
        },
    )
    await store.insert(config.user_id, summary_msg)
    logger.info(f"Interval summary stored ({len(window_events)} events, {len(summary)} chars)")

    # Refresh today's overview
    try:
        await _update_today_overview()
    except Exception as e:
        logger.warning(f"Overview refresh failed: {e}")


async def _update_today_overview():
    """Generate/update cached overview for today. Called hourly + at midnight."""
    zone = timezone(timedelta(hours=8))
    today = datetime.now(zone).strftime("%Y-%m-%d")
    yest = (datetime.now(zone) - timedelta(days=1)).strftime("%Y-%m-%d")

    day_start = f"{today}T00:00:00+08:00"
    day_end = f"{today}T23:59:59+08:00"
    yest_start = f"{yest}T00:00:00+08:00"
    yest_end = f"{yest}T23:59:59+08:00"

    t_stats = compute_stats(await store.query_range(config.user_id, start=day_start, end=day_end, limit=2000))
    y_stats = compute_stats(await store.query_range(config.user_id, start=yest_start, end=yest_end, limit=2000))

    overview_text = None
    try:
        lines = [f"{k}: {v}" for k, v in [
            ("步数", f"{t_stats.get('steps', 0)} 步"), ("编码", f"{t_stats.get('coding_minutes', 0):.0f} 分钟"),
            ("消费", f"¥{t_stats.get('total_spent', 0):.0f}"), ("屏幕", f"{t_stats.get('screen_minutes', 0):.0f} 分钟"),
            ("通知", f"{t_stats.get('notification_count', 0)} 条"), ("睡眠", f"{t_stats.get('sleep_hours', 0):.1f} 小时"),
        ]]
        ylines = [f"{k}: {v}" for k, v in [
            ("步数", f"{y_stats.get('steps', 0)} 步"), ("编码", f"{y_stats.get('coding_minutes', 0):.0f} 分钟"),
            ("消费", f"¥{y_stats.get('total_spent', 0):.0f}"), ("屏幕", f"{y_stats.get('screen_minutes', 0):.0f} 分钟"),
            ("通知", f"{y_stats.get('notification_count', 0)} 条"), ("睡眠", f"{y_stats.get('sleep_hours', 0):.1f} 小时"),
        ]]
        prompt = f"用2-3句温暖中文总结今天({today}) vs 昨天({yest})的概况。\n今天:\n" + "\n".join(lines) + "\n\n昨天:\n" + "\n".join(ylines)
        overview_text = await call_llm(prompt, model=FAST_MODEL, max_tokens=200)
    except Exception as e:
        logger.warning(f"Overview generation failed: {e}")

    cards = _build_overview_cards_from_snapshot(t_stats, y_stats)
    _overview_cache[today] = {"text": overview_text, "cards": cards}


@asynccontextmanager
async def lifespan(app: FastAPI):
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    await store.init()
    scheduler.every_interval(minutes=60, fn=_interval_summary_job, name="interval-summary")
    scheduler.every_day(hour=0, minute=0, fn=_daily_summary_job, name="daily-summary")
    scheduler.every_day(hour=0, minute=5, fn=_weekly_summary_job, name="weekly-summary")
    scheduler.every_day(hour=0, minute=10, fn=_monthly_summary_job, name="monthly-summary")
    yield
    scheduler.stop()
    await store.close()


app = FastAPI(title="Zendo Server", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


# ─── REST API ────────────────────────────────────────────

@app.get("/ping")
async def ping():
    return {"status": "ok"}


@app.get("/events/{user_id}")
async def get_events(user_id: str, limit: int = 50, cursor: str | None = None, type: str | None = None):
    """Get events with cursor-based pagination. Optional type filter (e.g. ai.summary.interval)."""
    rows = await store.query(user_id, limit=limit + 1, before=cursor, event_type=type)
    has_more = len(rows) > limit
    if has_more:
        rows = rows[:limit]
    next_cursor = rows[-1]["timestamp"] if has_more else None
    return {"events": rows, "next_cursor": next_cursor}


@app.get("/stats/{user_id}")
async def get_stats(
    user_id: str,
    period: str = "today",
    date: str | None = None,
    with_insights: bool = False,
):
    """Get aggregated stats for a given period.

    period: "today" | "yesterday" | "week" | "month" | "date"
    date: required when period="date" (YYYY-MM-DD), used for "today"/"yesterday" offset
    with_insights: also generate AI insights comparing with previous period
    """
    now = datetime.now(timezone.utc)
    zone = timezone(timedelta(hours=8))
    local_now = now.astimezone(zone)

    if period == "today":
        target_date = local_now.strftime("%Y-%m-%d")
    elif period == "yesterday":
        yesterday = local_now - timedelta(days=1)
        target_date = yesterday.strftime("%Y-%m-%d")
    elif period == "date" and date:
        target_date = date
    elif period == "week":
        target_date = local_now.strftime("%Y-%m-%d")
    elif period == "month":
        target_date = local_now.strftime("%Y-%m-%d")
    else:
        return {"error": f"Invalid period: {period}"}, 400

    # Fetch events
    if period in ("today", "yesterday", "date"):
        day_start = f"{target_date}T00:00:00+08:00"
        day_end = f"{target_date}T23:59:59+08:00"
        events = await store.query_range(user_id, start=day_start, end=day_end, limit=2000)
        stats = compute_stats(events)
        stats["date"] = target_date

        yesterday_stats = None
        if with_insights:
            yest_date = (datetime.fromisoformat(target_date) - timedelta(days=1)).strftime("%Y-%m-%d")
            yest_start = f"{yest_date}T00:00:00+08:00"
            yest_end = f"{yest_date}T23:59:59+08:00"
            yest_events = await store.query_range(user_id, start=yest_start, end=yest_end, limit=2000)
            yesterday_stats = compute_stats(yest_events)
            yesterday_stats["date"] = yest_date

    elif period == "week":
        # Monday of this week
        weekday = local_now.weekday()
        monday = local_now - timedelta(days=weekday)
        week_start = monday.strftime("%Y-%m-%dT00:00:00+08:00")
        events = await store.query_range(user_id, start=week_start, limit=5000)
        stats = compute_stats(events)
        stats["date"] = target_date
        stats["week_start"] = monday.strftime("%Y-%m-%d")

        yesterday_stats = None
        if with_insights:
            last_monday = monday - timedelta(days=7)
            last_week_start = last_monday.strftime("%Y-%m-%dT00:00:00+08:00")
            last_events = await store.query_range(user_id, start=last_week_start, end=week_start, limit=5000)
            yesterday_stats = compute_stats(last_events)

    elif period == "month":
        month_start = local_now.replace(day=1).strftime("%Y-%m-%dT00:00:00+08:00")
        events = await store.query_range(user_id, start=month_start, limit=10000)
        stats = compute_stats(events)
        stats["date"] = target_date
        stats["month_start"] = month_start[:10]
        yesterday_stats = None

    result = {"period": period, "stats": stats}

    if with_insights:
        # Check cache first (populated by midnight job)
        cached_insights = _insights_cache.get(target_date)
        if cached_insights:
            result["insights"] = cached_insights
        elif yesterday_stats:
            insights = await generate_insights(stats, yesterday_stats)
            _insights_cache[target_date] = insights
            result["insights"] = insights

    return result


# Caches: updated by scheduled jobs, read by endpoints (no AI calls on-demand)
_overview_cache: dict[str, dict] = {}
_insights_cache: dict[str, list] = {}

def _build_overview_cards_from_snapshot(stats: dict, yest_stats: dict | None) -> list[dict]:
    """Build stat cards from stored stats snapshot (no DB query needed)."""
    def _cmp(key):
        v, yv = stats.get(key), (yest_stats or {}).get(key)
        if v is not None and yv is not None and yv != 0:
            pct = (v - yv) / yv * 100
            return f"{'+' if pct > 0 else ''}{pct:.0f}%", "up" if pct > 0 else "down" if pct < 0 else None
        return None, None
    def _card(key, icon, label, value, unit):
        c, t = _cmp(key)
        card = {"key": key, "icon": icon, "label": label, "value": value, "unit": unit}
        if c: card["compare"] = c; card["trend"] = t
        return card
    return [
        _card("steps", "footprints", "步数", stats.get("steps", 0) or 0, "步"),
        _card("coding_minutes", "code-2", "编码", _fmt_min(stats.get("coding_minutes", 0)), ""),
        _card("total_spent", "shopping-cart", "消费", int(stats.get("total_spent", 0) or 0), "元"),
        _card("screen_minutes", "smartphone", "屏幕", _fmt_min(stats.get("screen_minutes", 0)), ""),
        _card("notification_count", "bell", "通知", stats.get("notification_count", 0) or 0, "条"),
        _card("sleep_hours", "moon", "睡眠", round(stats.get("sleep_hours", 0) or 0, 1), "小时"),
    ]

@app.get("/overview/{user_id}")
async def get_overview(user_id: str, date: str | None = None):
    """Get AI-generated daily overview. Served from cache (updated hourly). Never calls AI."""
    zone = timezone(timedelta(hours=8))
    target_date = date or datetime.now(zone).strftime("%Y-%m-%d")

    # 1. Memory cache (updated by hourly job)
    cached = _overview_cache.get(target_date)
    if cached:
        return {"date": target_date, "text": cached["text"], "cards": cached["cards"]}

    # 2. Stored daily summary event (for past days)
    daily_events = await store.query(user_id, limit=5, event_type="ai.summary.daily")
    for e in daily_events:
        try:
            raw = json.loads(e.get("raw_data", "{}"))
        except Exception:
            raw = {}
        if raw.get("date") == target_date:
            cards = _build_overview_cards_from_snapshot(
                raw.get("stats", {}), raw.get("yest_stats")
            ) if raw.get("stats") else []
            return {"date": target_date, "text": raw.get("overview"), "cards": cards}

    # 3. No data yet — compute cards from stats, no AI text
    day_start = f"{target_date}T00:00:00+08:00"
    day_end = f"{target_date}T23:59:59+08:00"
    yest_date = (datetime.fromisoformat(target_date) - timedelta(days=1)).strftime("%Y-%m-%d")
    yest_start = f"{yest_date}T00:00:00+08:00"
    yest_end = f"{yest_date}T23:59:59+08:00"

    stats = compute_stats(await store.query_range(user_id, start=day_start, end=day_end, limit=2000))
    yest_stats = compute_stats(await store.query_range(user_id, start=yest_start, end=yest_end, limit=2000))
    cards = _build_overview_cards_from_snapshot(stats, yest_stats)
    return {"date": target_date, "text": None, "cards": cards}


@app.get("/events/{user_id}/hour")
async def get_events_hour(user_id: str, date: str, hour: int, limit: int = 100):
    """Get raw events for a specific hour (UTC+8)."""
    zone = timezone(timedelta(hours=8))
    utc_zone = timezone.utc
    # Convert Beijing time range to UTC for SQLite comparison
    beijing_start = datetime.fromisoformat(f"{date}T{hour:02d}:00:00").replace(tzinfo=zone)
    beijing_end = datetime.fromisoformat(f"{date}T{hour:02d}:59:59").replace(tzinfo=zone)
    start = beijing_start.astimezone(utc_zone).isoformat()
    end = beijing_end.astimezone(utc_zone).isoformat()
    rows = await store.query_range(user_id, start=start, end=end, limit=limit)
    return {"events": rows, "hour": hour, "date": date}


def _fmt_min(m: float) -> str:
    if not m or m <= 0:
        return "—"
    if m >= 60:
        return f"{m/60:.1f}h"
    return f"{m:.0f}m"


@app.post("/summary/{user_id}/{date}")
async def trigger_summary(user_id: str, date: str):
    """Generate a daily summary for a given date (YYYY-MM-DD)."""
    all_events = await store.query(user_id, limit=1000)
    day_events = [e for e in all_events if e["timestamp"].startswith(date)]

    if not day_events:
        day_events = all_events[:200]

    try:
        summary = await generate_daily_summary(day_events)
    except RuntimeError as e:
        return {"error": str(e), "hint": "Set ANTHROPIC_API_KEY or ai.api_key in config.yaml"}

    summary_msg = Message(
        msg_id=str(uuid.uuid4()),
        msg_type=MsgType.EVENT,
        sender=Sender.SERVER,
        timestamp=datetime.now(timezone.utc).isoformat(),
        payload={
            "event_id": str(uuid.uuid4()),
            "event_type": "ai.summary.daily",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "raw": {"date": date, "summary": summary},
        },
    )
    await store.insert(user_id, summary_msg)
    _overview_cache.pop(date, None)  # invalidate overview cache
    return {"date": date, "summary": summary, "event_count": len(day_events)}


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
    """Receive audio file from Android, return URL for use in mobile.voice event."""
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


# ─── WebSocket ───────────────────────────────────────────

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

                # Voice: audio uploaded, needs ASR + parse
                if event_type == "mobile.voice":
                    transcript = event_raw.get("transcript", "")
                    audio_url = event_raw.get("audio_url", "")
                    if transcript:
                        asyncio.create_task(_handle_user_input(user_id, event_id, transcript))
                    elif audio_url:
                        asyncio.create_task(_handle_audio_parse(user_id, event_id, audio_url))

                # Text: already has text, parse directly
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


# ─── AI pipeline helpers ─────────────────────────────────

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
        # Relay to desktop for execution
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
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    import uvicorn
    uvicorn.run("main:app", host=config.host, port=config.port, reload=True)
