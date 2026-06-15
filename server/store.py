import json
from datetime import datetime, timezone
from pathlib import Path

import aiosqlite

from models import Message, MsgType


SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id              TEXT PRIMARY KEY,
    user_id         TEXT NOT NULL,
    timestamp       TEXT NOT NULL,
    source          TEXT NOT NULL,
    event_type      TEXT NOT NULL,
    raw_data        TEXT NOT NULL,
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_events_user_time
    ON events(user_id, timestamp DESC);

CREATE INDEX IF NOT EXISTS idx_events_type
    ON events(user_id, event_type);
"""


class EventStore:
    def __init__(self, db_path: str):
        self.db_path = db_path
        self.db: aiosqlite.Connection | None = None

    async def init(self) -> None:
        db_dir = Path(self.db_path).parent
        db_dir.mkdir(parents=True, exist_ok=True)

        self.db = await aiosqlite.connect(self.db_path)
        self.db.row_factory = aiosqlite.Row
        await self.db.execute("PRAGMA journal_mode=WAL;")
        await self.db.executescript(SCHEMA)
        await self.db.commit()

    async def insert(self, user_id: str, msg: Message) -> str:
        payload = msg.payload

        if msg.msg_type == MsgType.EVENT:
            source = msg.sender.value
            event_type = payload.get("event_type", "unknown")
            event_id = payload.get("event_id", msg.msg_id)
            raw = json.dumps(payload.get("raw", {}))
        else:
            source = msg.sender.value
            event_type = msg.msg_type.value
            event_id = msg.msg_id
            raw = json.dumps(payload)

        timestamp = msg.timestamp or datetime.now(timezone.utc).isoformat()

        await self.db.execute(
            "INSERT OR IGNORE INTO events(id, user_id, timestamp, source, event_type, raw_data) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (event_id, user_id, timestamp, source, event_type, raw),
        )
        await self.db.commit()
        return event_id

    async def query(
        self, user_id: str, limit: int = 100, before: str | None = None, event_type: str | None = None,
    ) -> list[dict]:
        base = "SELECT * FROM events WHERE user_id = ?"
        params: list = [user_id]
        if event_type:
            base += " AND event_type = ?"
            params.append(event_type)
        if before:
            base += " AND timestamp < ?"
            params.append(before)
        base += " ORDER BY timestamp DESC LIMIT ?"
        params.append(limit)
        rows = await self.db.execute_fetchall(base, tuple(params))
        return [dict(r) for r in rows]

    async def query_range(
        self, user_id: str, start: str, end: str | None = None, limit: int = 500
    ) -> list[dict]:
        """Query events within a timestamp range [start, end)."""
        if end:
            rows = await self.db.execute_fetchall(
                "SELECT * FROM events WHERE user_id = ? AND timestamp >= ? AND timestamp < ? "
                "ORDER BY timestamp DESC LIMIT ?",
                (user_id, start, end, limit),
            )
        else:
            rows = await self.db.execute_fetchall(
                "SELECT * FROM events WHERE user_id = ? AND timestamp >= ? "
                "ORDER BY timestamp DESC LIMIT ?",
                (user_id, start, limit),
            )
        return [dict(r) for r in rows]

    async def query_range_all(
        self, user_id: str, start: str, end: str | None = None
    ) -> list[dict]:
        """Return ALL events in a range using chunked queries. No limit truncation."""
        results: list[dict] = []
        cursor = None  # use timestamp DESC, so cursor is the oldest fetched so far
        chunk_size = 2000

        while True:
            if cursor:
                if end:
                    rows = await self.db.execute_fetchall(
                        "SELECT * FROM events WHERE user_id = ? AND timestamp >= ? "
                        "AND timestamp < ? AND timestamp < ? "
                        "ORDER BY timestamp DESC LIMIT ?",
                        (user_id, start, end, cursor, chunk_size),
                    )
                else:
                    rows = await self.db.execute_fetchall(
                        "SELECT * FROM events WHERE user_id = ? AND timestamp >= ? "
                        "AND timestamp < ? "
                        "ORDER BY timestamp DESC LIMIT ?",
                        (user_id, start, cursor, chunk_size),
                    )
            else:
                if end:
                    rows = await self.db.execute_fetchall(
                        "SELECT * FROM events WHERE user_id = ? AND timestamp >= ? "
                        "AND timestamp < ? "
                        "ORDER BY timestamp DESC LIMIT ?",
                        (user_id, start, end, chunk_size),
                    )
                else:
                    rows = await self.db.execute_fetchall(
                        "SELECT * FROM events WHERE user_id = ? AND timestamp >= ? "
                        "ORDER BY timestamp DESC LIMIT ?",
                        (user_id, start, chunk_size),
                    )

            if not rows:
                break

            results.extend(dict(r) for r in rows)
            if len(rows) < chunk_size:
                break

            # Cursor = timestamp of the oldest row in this chunk
            cursor = rows[-1]["timestamp"]

        return results

    async def query_latest_by_type(
        self, user_id: str, event_type: str, limit: int = 7
    ) -> list[dict]:
        """Query latest events of a specific type using the index."""
        rows = await self.db.execute_fetchall(
            "SELECT * FROM events WHERE user_id = ? AND event_type = ? "
            "ORDER BY timestamp DESC LIMIT ?",
            (user_id, event_type, limit),
        )
        return [dict(r) for r in rows]

    async def close(self) -> None:
        if self.db:
            await self.db.close()
