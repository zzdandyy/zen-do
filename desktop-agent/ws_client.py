import asyncio
import json
import logging
from pathlib import Path

import aiosqlite
import websockets

from config import Config

logger = logging.getLogger(__name__)


class WsClient:
    def __init__(self, config: Config):
        self.config = config
        self.ws: websockets.ClientConnection | None = None
        self._db: aiosqlite.Connection | None = None
        self._connected = asyncio.Event()

    async def _get_db(self) -> aiosqlite.Connection:
        if self._db is None:
            db_dir = Path(self.config.db_path).parent
            db_dir.mkdir(parents=True, exist_ok=True)
            self._db = await aiosqlite.connect(self.config.db_path)
            await self._db.execute("PRAGMA journal_mode=WAL;")
            await self._db.execute(
                "CREATE TABLE IF NOT EXISTS offline_queue ("
                "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
                "  data TEXT NOT NULL,"
                "  created_at TEXT NOT NULL DEFAULT (datetime('now'))"
                ")"
            )
            await self._db.commit()
        return self._db

    @property
    def is_connected(self) -> bool:
        return self._connected.is_set()

    async def connect(self):
        url = f"{self.config.server_url}/ws/{self.config.user_id}/desktop"
        while True:
            try:
                self.ws = await websockets.connect(url)
                self._connected.set()
                logger.info("Connected to server")
                await self._flush_offline_queue()
                await self._listen()
            except (websockets.ConnectionClosed, OSError) as e:
                self._connected.clear()
                logger.warning(f"Disconnected: {e}, retrying in 5s...")
                await asyncio.sleep(5)

    async def _listen(self):
        async for raw in self.ws:
            msg = json.loads(raw)
            msg_type = msg.get("msg_type", "")
            if msg_type == "command":
                await self._on_command(msg)
            elif msg_type == "ack":
                logger.debug(f"ACK: {msg.get('payload', {}).get('ack_msg_id')}")

    async def _on_command(self, msg: dict):
        """Override this in main.py to handle commands."""
        logger.info(f"Received command: {msg}")

    async def send(self, msg: dict) -> bool:
        if self.ws and self._connected.is_set():
            try:
                await self.ws.send(json.dumps(msg))
                return True
            except websockets.ConnectionClosed:
                self._connected.clear()
        await self._enqueue_offline(msg)
        return False

    async def _enqueue_offline(self, msg: dict):
        db = await self._get_db()
        await db.execute("INSERT INTO offline_queue (data) VALUES (?)", (json.dumps(msg),))
        await db.commit()
        logger.info("Message queued for offline delivery")

    async def _flush_offline_queue(self):
        db = await self._get_db()
        cursor = await db.execute("SELECT id, data FROM offline_queue ORDER BY id")
        rows = await cursor.fetchall()
        for row_id, data in rows:
            if self.ws and self._connected.is_set():
                try:
                    await self.ws.send(data)
                    await db.execute("DELETE FROM offline_queue WHERE id = ?", (row_id,))
                except Exception:
                    break
        await db.commit()
        count = len(rows)
        if count:
            logger.info(f"Flushed {count} offline messages")

    async def close(self):
        if self.ws:
            await self.ws.close()
        if self._db:
            await self._db.close()
