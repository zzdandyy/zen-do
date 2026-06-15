import json
import logging
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from aiohttp import web

from config import Config

logger = logging.getLogger(__name__)


def _web_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "web"
    return Path(__file__).parent / "web"


WEB_DIR = _web_dir()


class HttpServer:
    """Local HTTP server (localhost:19199) that receives events from hooks and serves Web UI."""

    def __init__(self, config: Config, on_event=None):
        self.config = config
        self.on_event = on_event  # async callback(event_dict)
        self.app = web.Application()
        self._setup_routes()
        self._runner: web.AppRunner | None = None

    def _setup_routes(self):
        self.app.router.add_post("/event", self._handle_event)
        self.app.router.add_get("/ping", self._handle_ping)
        self.app.router.add_get("/api/config", self._handle_config)
        self.app.router.add_get("/", self._handle_index)
        self.app.router.add_get("/favicon.ico", self._handle_favicon)

        # Static assets
        assets_dir = WEB_DIR / "assets"
        if assets_dir.exists():
            self.app.router.add_static("/assets/", path=str(assets_dir), name="assets")

    async def start(self):
        self._runner = web.AppRunner(self.app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", self.config.http_port)
        await site.start()
        logger.info(f"Web UI: http://127.0.0.1:{self.config.http_port}")

    def _rest_api_url(self) -> str:
        url = self.config.server_url
        url = url.replace("ws://", "http://").replace("wss://", "https://")
        if not url.startswith("http://localhost") and not url.startswith("http://127."):
            if not url.endswith("/zen-do/api"):
                url = url.rstrip("/") + "/zen-do/api"
        return url

    async def _handle_config(self, request: web.Request) -> web.Response:
        return web.json_response({"api_url": self._rest_api_url()})

    async def _handle_index(self, request: web.Request) -> web.Response:
        index = WEB_DIR / "index.html"
        if index.exists():
            return web.FileResponse(index)
        return web.Response(text="Zendo Agent — Web UI not found", status=404)

    async def _handle_favicon(self, request: web.Request) -> web.Response:
        favicon = WEB_DIR / "assets" / "favicon.png"
        if favicon.exists():
            return web.FileResponse(favicon)
        return web.Response(status=404)

    async def _handle_ping(self, request: web.Request) -> web.Response:
        return web.json_response({"status": "ok"})

    async def _handle_event(self, request: web.Request) -> web.Response:
        try:
            data = await request.json()
        except json.JSONDecodeError:
            return web.json_response({"error": "invalid json"}, status=400)

        event_type = data.get("event_type", "unknown")
        event_id = str(uuid.uuid4())

        logger.debug(f"HTTP event: {event_type}")

        if self.on_event:
            await self.on_event({
                "event_type": event_type,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "raw": data.get("raw", {}),
            })

        return web.json_response({"status": "ok", "event_id": event_id})

    async def stop(self):
        if self._runner:
            await self._runner.cleanup()
