import asyncio
import logging
import platform
import subprocess
import time
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

POLL_INTERVAL = 2  # seconds
PREVIEW_MAX_LEN = 200


class ClipboardMonitor:
    """Monitors clipboard for text copy events."""

    def __init__(self, on_event=None):
        self.on_event = on_event
        self._running = False
        self._prev_text: str | None = None
        self._last_change_count: int = -1

    async def run(self):
        self._running = True
        logger.info("ClipboardMonitor started")

        system = platform.system()
        while self._running:
            await asyncio.sleep(POLL_INTERVAL)
            try:
                if system == "Darwin":
                    text = _get_clipboard_macos()
                elif system == "Linux":
                    text = _get_clipboard_linux()
                else:
                    continue
            except Exception:
                continue

            if text is None or text == self._prev_text:
                continue

            self._prev_text = text
            preview = text[:PREVIEW_MAX_LEN] if text else ""
            await self._emit("desktop.clipboard.copy", {
                "length": len(text or ""),
                "text_preview": preview,
            })

    async def _emit(self, event_type: str, raw: dict):
        if self.on_event:
            await self.on_event({
                "event_type": event_type,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "raw": raw,
            })

    def stop(self):
        self._running = False


def _get_clipboard_macos() -> str | None:
    try:
        result = subprocess.run(
            ["pbpaste"],
            capture_output=True, text=True, timeout=2
        )
        if result.returncode == 0:
            return result.stdout
    except Exception:
        pass
    return None


def _get_clipboard_linux() -> str | None:
    try:
        result = subprocess.run(
            ["xclip", "-selection", "clipboard", "-o"],
            capture_output=True, text=True, timeout=2
        )
        if result.returncode == 0:
            return result.stdout
    except Exception:
        pass
    return None
