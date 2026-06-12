import asyncio
import logging
import platform
import time
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


class SystemWatcher:
    """Watches system lock/unlock and sleep/wake events."""

    def __init__(self, on_event=None):
        self.on_event = on_event  # async callback(event_dict)
        self._running = False
        self._prev_locked: bool | None = None

    async def run(self):
        self._running = True
        system = platform.system()

        if system == "Darwin":
            await self._run_macos()
        elif system == "Linux":
            await self._run_linux()
        else:
            logger.warning(f"SystemWatcher not supported on {system}")

    async def _run_macos(self):
        import Quartz

        logger.info("SystemWatcher started (macOS)")

        while self._running:
            try:
                d = Quartz.CGSessionCopyCurrentDictionary()
                locked = bool(d and d.get("CGSSessionScreenIsLocked", False))
            except Exception:
                locked = False

            if self._prev_locked is not None and locked != self._prev_locked:
                event_type = "desktop.system.lock" if locked else "desktop.system.unlock"
                await self._emit(event_type, {"locked": locked})
                logger.info(f"System event: {event_type}")

            self._prev_locked = locked
            await asyncio.sleep(1)

    async def _run_linux(self):
        import subprocess

        logger.info("SystemWatcher started (Linux)")

        # Monitor logind for lock/unlock via gdbus
        proc = await asyncio.create_subprocess_exec(
            "gdbus", "monitor", "--system",
            "--dest", "org.freedesktop.login1",
            "--object-path", "/org/freedesktop/login1",
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )

        while self._running:
            try:
                line = await asyncio.wait_for(
                    proc.stdout.readline(), timeout=1.0
                )
            except asyncio.TimeoutError:
                continue

            if not line:
                break

            text = line.decode(errors="ignore")
            if "Lock" in text:
                await self._emit("desktop.system.lock", {"locked": True})
            elif "Unlock" in text:
                await self._emit("desktop.system.unlock", {"locked": False})

        if proc.returncode is None:
            proc.terminate()

    async def _emit(self, event_type: str, raw: dict):
        if self.on_event:
            await self.on_event({
                "event_type": event_type,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "raw": raw,
            })

    def stop(self):
        self._running = False
