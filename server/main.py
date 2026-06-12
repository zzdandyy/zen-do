import asyncio
import json
import logging
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from ai.summarizer import generate_daily_summary
from ai.voice_parser import parse_voice
from config import Config
from hub import WsHub
from models import Message, MsgType, Sender
from scheduler import Scheduler
from store import EventStore

logger = logging.getLogger(__name__)

config = Config.load()
hub = WsHub()
store = EventStore(config.db_path)
scheduler = Scheduler()


async def _daily_summary_job():
    """Auto-generate daily summary at configured time (default 22:00)."""
    today = datetime.now().strftime("%Y-%m-%d")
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

    summary_msg = Message(
        msg_id=str(uuid.uuid4()),
        msg_type=MsgType.EVENT,
        sender=Sender.SERVER,
        timestamp=datetime.now(timezone.utc).isoformat(),
        payload={
            "event_id": str(uuid.uuid4()),
            "event_type": "ai.summary.daily",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "raw": {"date": today, "summary": summary, "event_count": len(day_events)},
        },
    )
    await store.insert(config.user_id, summary_msg)
    logger.info(f"Daily summary generated ({len(day_events)} events, {len(summary)} chars)")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await store.init()
    scheduler.every_day(hour=22, minute=0, fn=_daily_summary_job, name="daily-summary")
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
async def get_events(user_id: str, limit: int = 100, before: str | None = None):
    rows = await store.query(user_id, limit=limit, before=before)
    return {"events": rows}


@app.post("/summary/{user_id}/{date}")
async def trigger_summary(user_id: str, date: str):
    """Generate a daily summary for a given date (YYYY-MM-DD)."""
    all_events = await store.query(user_id, limit=1000)
    day_events = [e for e in all_events if e["timestamp"].startswith(date)]

    if not day_events:
        # fallback: use all events for testing
        day_events = all_events[:200]

    try:
        summary = await generate_daily_summary(day_events)
    except RuntimeError as e:
        return {"error": str(e), "hint": "Set ANTHROPIC_API_KEY or ai.api_key in config.yaml"}

    # Store as event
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

                # Trigger voice parsing in background for voice events
                if msg.payload.get("event_type") == "mobile.voice":
                    transcript = msg.payload.get("raw", {}).get("transcript", "")
                    if transcript:
                        asyncio.create_task(_handle_voice(user_id, event_id, transcript))

            elif msg.msg_type == MsgType.COMMAND:
                await store.insert(user_id, msg)
                relayed = await hub.relay_to_desktop(user_id, msg.model_dump())
                ack = Message.create(
                    MsgType.ACK, Sender.SERVER,
                    {"ack_msg_id": msg.msg_id, "relayed": relayed},
                )
                await websocket.send_text(ack.model_dump_json())

            elif msg.msg_type == MsgType.COMMAND_RESULT:
                await store.insert(user_id, msg)
                await hub.relay_to_mobile(user_id, msg.model_dump())

            elif msg.msg_type == MsgType.HEARTBEAT:
                ack = Message.create(MsgType.ACK, Sender.SERVER, {"ack_msg_id": msg.msg_id})
                await websocket.send_text(ack.model_dump_json())

    except WebSocketDisconnect:
        await hub.disconnect(user_id, device_type)


# ─── AI pipeline helpers ─────────────────────────────────

async def _handle_voice(user_id: str, event_id: str, transcript: str):
    """Background task: parse voice → store results → execute commands."""
    try:
        result = await parse_voice(transcript)
        await _store_parsed_results(user_id, event_id, result, transcript)
    except Exception as e:
        logger.error(f"Voice parsing failed for {event_id}: {e}")


async def _store_parsed_results(user_id: str, voice_event_id: str, result: dict, transcript: str):
    """Store AI parsed results as ai.parsed events and execute commands."""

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
