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
from ai.sense_maker import SnapshotCache
from ai.utils import LOCAL_TZ, local_now, today_str, utc_range_for_local_date, utc_range_for_local_hour
from ai.voice_parser import parse_voice
from config import Config
from hub import WsHub
from models import Message, MsgType, Sender
from pipeline import generate_summary, run_snapshot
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
snapshot_cache = SnapshotCache()

AUDIO_DIR = Path(config.db_path).parent / "audio"


# ── Scheduled Jobs ──────────────────────────────────────────────

async def _snapshot_0900():
    """Morning snapshot — 09:00, covers 00:00-09:00."""
    date_str = today_str()
    await run_snapshot(store, config.user_id, date_str, "09:00", snapshot_cache, summary_cache)


async def _snapshot_1200():
    """Midday snapshot — 12:00, covers 09:00-12:00."""
    date_str = today_str()
    await run_snapshot(store, config.user_id, date_str, "12:00", snapshot_cache, summary_cache)


async def _snapshot_1600():
    """Afternoon snapshot — 16:00, covers 12:00-16:00."""
    date_str = today_str()
    await run_snapshot(store, config.user_id, date_str, "16:00", snapshot_cache, summary_cache)


async def _snapshot_2100():
    """Evening snapshot — 21:00, covers 16:00-21:00."""
    date_str = today_str()
    await run_snapshot(store, config.user_id, date_str, "21:00", snapshot_cache, summary_cache)


async def _snapshot_0001():
    """Daily final — 00:01, covers 21:00-24:00, persists as ai.summary.daily."""
    zone = timezone(timedelta(hours=8))
    now = datetime.now(zone)
    target_date = (now - timedelta(hours=1)).strftime("%Y-%m-%d")
    await run_snapshot(store, config.user_id, target_date, "00:01", snapshot_cache, summary_cache)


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


# ── Lifespan ────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    await store.init()
    # Snapshot schedule (5 nodes per day)
    scheduler.every_day(hour=9, minute=1, fn=_snapshot_0900, name="snapshot-0900")
    scheduler.every_day(hour=12, minute=1, fn=_snapshot_1200, name="snapshot-1200")
    scheduler.every_day(hour=16, minute=1, fn=_snapshot_1600, name="snapshot-1600")
    scheduler.every_day(hour=21, minute=1, fn=_snapshot_2100, name="snapshot-2100")
    scheduler.every_day(hour=0, minute=1, fn=_snapshot_0001, name="snapshot-0001")
    # Weekly / Monthly
    scheduler.every_day(hour=0, minute=5, fn=_weekly_job,
                        name="weekly-summary", days_of_week=[0])  # Monday only
    scheduler.every_day(hour=0, minute=10, fn=_monthly_job,
                        name="monthly-summary", days_of_month=[1])  # 1st only
    yield
    scheduler.stop()
    await store.close()


app = FastAPI(title="Zendo Server", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


# ─── REST API ────────────────────────────────────────────────────

@app.get("/ping")
async def ping():
    return {"status": "ok"}


# ── Events ──────────────────────────────────────────────────────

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


# ── Stats ───────────────────────────────────────────────────────

@app.get("/stats/{user_id}")
async def get_stats(
    user_id: str,
    period: str = "today",
    date: str | None = None,
    with_insights: bool = False,
):
    """Get aggregated stats. No dependency on hourly blocks — uses raw events + cache."""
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
            # Check daily summary cache first (may have state_timeline-based sleep)
            cached = await summary_cache.get(user_id, "daily", target_date)

            # Compute stats from raw events for real-time data
            events = await store.query_range_all(user_id, start, end)
            raw_events = [e for e in events
                          if not e.get("event_type", "").startswith("ai.summary.")
                          and e.get("event_type") != "ai.stats.hourly"]
            stats = compute_stats(raw_events) if raw_events else {
                "steps": 0, "coding_minutes": 0, "git_commits": 0,
                "total_spent": 0.0, "screen_minutes": 0, "desktop_minutes": 0,
                "commute_minutes": 0, "notification_count": 0,
                "sleep_hours": 0.0, "nap_hours": 0.0,
                "top_apps": [], "consumption_items": [],
                "activity_types": [], "top_browser_domains": [],
                "notification_by_app": [], "idle_segments": [],
            }

            # If cached daily summary has LLM-detected sleep, prefer it
            if cached:
                cached_stats = cached.get("stats", {})
                if cached_stats.get("sleep_hours", 0) > 0 or cached_stats.get("nap_hours", 0) > 0:
                    stats["sleep_hours"] = cached_stats.get("sleep_hours", 0.0)
                    stats["nap_hours"] = cached_stats.get("nap_hours", 0.0)

            stats["date"] = target_date
        else:
            # Past dates: prefer daily cache
            cached = await summary_cache.get(user_id, "daily", target_date)
            if cached and cached.get("stats"):
                stats = {**cached["stats"], "date": target_date}
            else:
                events = await store.query_range_all(user_id, start, end)
                raw_events = [e for e in events
                              if not e.get("event_type", "").startswith("ai.summary.")
                              and e.get("event_type") != "ai.stats.hourly"]
                stats = compute_stats(raw_events) if raw_events else {}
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


# ── Overview ─────────────────────────────────────────────────────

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
    """Returns overview (from daily cache) + stat cards + state_timeline + insights."""
    target_date = date or today_str()

    # Read from daily summary cache
    cached = await summary_cache.get(user_id, "daily", target_date)

    overview_text = cached.get("overview") if cached else None
    insights = cached.get("insights", []) if cached else []
    state_timeline = cached.get("state_timeline", []) if cached else []
    key_events = cached.get("key_events", []) if cached else []

    # Cards: for today, compute from raw events; for past, use cache
    zone = timezone(timedelta(hours=8))
    start, end = utc_range_for_local_date(target_date)

    if target_date == today_str():
        # Today: compute stats from raw events for real-time values
        events = await store.query_range_all(user_id, start, end)
        raw_events = [e for e in events
                      if not e.get("event_type", "").startswith("ai.summary.")
                      and e.get("event_type") != "ai.stats.hourly"]
        card_stats = compute_stats(raw_events) if raw_events else {
            "steps": 0, "coding_minutes": 0, "total_spent": 0.0,
            "screen_minutes": 0, "notification_count": 0,
            "sleep_hours": 0.0, "nap_hours": 0.0,
        }
        # Prefer LLM-detected sleep from cache if available
        cached_stats = cached.get("stats", {}) if cached else {}
        if cached_stats.get("sleep_hours", 0) > 0 or cached_stats.get("nap_hours", 0) > 0:
            card_stats["sleep_hours"] = cached_stats["sleep_hours"]
            card_stats["nap_hours"] = cached_stats["nap_hours"]
        # Use snapshot cache for interim state_timeline on today
        if not state_timeline:
            snap = snapshot_cache.get(user_id, target_date)
            if snap:
                state_timeline = snap.get("state_timeline", [])
                key_events = snap.get("key_events", [])
    else:
        # Past: prefer cache, fallback to compute_stats
        if cached and cached.get("stats"):
            card_stats = cached["stats"]
        else:
            events = await store.query_range_all(user_id, start, end)
            raw_events = [e for e in events
                          if not e.get("event_type", "").startswith("ai.summary.")
                          and e.get("event_type") != "ai.stats.hourly"]
            card_stats = compute_stats(raw_events) if raw_events else {
                "steps": 0, "coding_minutes": 0, "total_spent": 0.0,
                "screen_minutes": 0, "notification_count": 0,
                "sleep_hours": 0.0, "nap_hours": 0.0,
            }

    return {
        "date": target_date,
        "text": overview_text,
        "cards": _build_overview_cards(card_stats),
        "stats": card_stats,
        "insights": insights,
        "state_timeline": state_timeline,
        "key_events": key_events,
    }


# ── Hourly (deprecated — returns empty for backward compat) ─────

@app.get("/hourly/{user_id}")
async def get_hourly(user_id: str, date: str | None = None):
    """[DEPRECATED] Hourly blocks are no longer generated in v4.
    Returns empty array for backward compatibility.
    Use /overview/{user_id} for state_timeline instead.
    """
    target_date = date or today_str()
    return {"date": target_date, "blocks": [], "count": 0}


# ── Unified Summary endpoints ────────────────────────────────────

@app.get("/summary/{user_id}/{period}")
async def get_summary(user_id: str, period: str, date: str | None = None):
    """Get a cached summary for a period. Never calls AI on demand.

    period: "daily" | "weekly" | "monthly"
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

    period: "daily" | "weekly" | "monthly"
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


# ── Voice / Audio ────────────────────────────────────────────────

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


# ── Delete events ──────────────────────────────────────────────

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
        snapshot_cache.invalidate(user_id, date)

    return {"deleted": deleted, "event_type": event_type, "date": date, "hour": hour}


# ── WebSocket ────────────────────────────────────────────────────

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


# ── AI pipeline helpers ──────────────────────────────────────────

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
