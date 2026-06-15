import asyncio
import logging
import uuid
import threading
from datetime import datetime, timezone

from config import Config
from file_watcher import FileWatcher
from http_server import HttpServer
from installer import install_git_hooks, install_shell_hook
from system_watcher import SystemWatcher
from activity_monitor import ActivityMonitor
from clipboard_monitor import ClipboardMonitor
from system_monitor import SystemMonitor
from tray import Tray
from ws_client import WsClient

logger = logging.getLogger(__name__)


class DesktopAgent:
    def __init__(self, config: Config):
        self.config = config
        self.ws = WsClient(config)
        self.tray = Tray(on_quit=self.shutdown)
        self.http: HttpServer | None = None
        self.file_watcher: FileWatcher | None = None
        self.system_watcher: SystemWatcher | None = None
        self.activity_monitor: ActivityMonitor | None = None
        self.clipboard_monitor: ClipboardMonitor | None = None
        self.system_monitor: SystemMonitor | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._running = False

    async def _emit(self, event_dict: dict) -> None:
        """Wrap a raw event dict into a Message and send to server."""
        msg = {
            "msg_id": str(uuid.uuid4()),
            "msg_type": "event",
            "sender": "desktop",
            "timestamp": event_dict.get("timestamp", datetime.now(timezone.utc).isoformat()),
            "payload": {
                "event_id": str(uuid.uuid4()),
                "event_type": event_dict["event_type"],
                "timestamp": event_dict.get("timestamp", datetime.now(timezone.utc).isoformat()),
                "raw": event_dict.get("raw", {}),
            },
        }
        sent = await self.ws.send(msg)
        if sent:
            event_type = event_dict["event_type"]
            logger.debug(f"Event emitted: {event_type}")

    async def run(self):
        self._loop = asyncio.get_running_loop()
        self._running = True

        # Local HTTP server for git/shell hooks
        self.http = HttpServer(self.config, on_event=self._emit)
        await self.http.start()

        # File watcher for edit tracking
        self.file_watcher = FileWatcher(self.config.watch_paths, on_event=self._emit)
        await self.file_watcher.run()

        # System watcher for lock/unlock/sleep/wake
        self.system_watcher = SystemWatcher(on_event=self._emit)
        asyncio.create_task(self.system_watcher.run())

        # Activity monitor for active window tracking
        self.activity_monitor = ActivityMonitor(on_event=self._emit)
        asyncio.create_task(self.activity_monitor.run())

        # Clipboard monitor
        self.clipboard_monitor = ClipboardMonitor(on_event=self._emit)
        asyncio.create_task(self.clipboard_monitor.run())

        # System monitor for WiFi, CPU/RAM, BT, USB, audio
        self.system_monitor = SystemMonitor(on_event=self._emit)
        asyncio.create_task(self.system_monitor.run())

        # Install hooks
        git_hooks = install_git_hooks(self.config)
        if git_hooks:
            logger.info(f"Installed {len(git_hooks)} git hooks")
        shell_hook = install_shell_hook(self.config)
        if shell_hook:
            logger.info(f"Shell hook installed in {shell_hook}")

        # Connect to server + tray status polling
        self.tray.set_status(False)

        async def _poll_status():
            while self._running:
                self.tray.set_status(self.ws.is_connected)
                await asyncio.sleep(2)

        await asyncio.gather(self.ws.connect(), _poll_status())

    def shutdown(self):
        logger.info("Shutting down...")
        self._running = False
        self.system_watcher.stop()
        if self._loop:
            self._loop.call_soon_threadsafe(self._async_shutdown)

    def _async_shutdown(self):
        async def _shutdown():
            if self.http:
                await self.http.stop()
            if self.file_watcher:
                await self.file_watcher.stop()
            if self.system_watcher:
                self.system_watcher.stop()
            if self.activity_monitor:
                self.activity_monitor.stop()
            if self.clipboard_monitor:
                self.clipboard_monitor.stop()
            if self.system_monitor:
                self.system_monitor.stop()
            await self.ws.close()
            self._loop.stop()

        asyncio.ensure_future(_shutdown())


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    config = Config.load()

    agent = DesktopAgent(config)

    # asyncio loop in daemon thread, pystray in main thread
    loop = asyncio.new_event_loop()

    def run_loop():
        asyncio.set_event_loop(loop)
        loop.create_task(agent.run())
        loop.run_forever()

    t = threading.Thread(target=run_loop, daemon=True)
    t.start()

    agent.tray.run()


if __name__ == "__main__":
    main()
