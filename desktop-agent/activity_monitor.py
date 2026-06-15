import asyncio
import logging
import subprocess
import time
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

POLL_INTERVAL = 2  # seconds


class ActivityMonitor:
    """Monitors active (frontmost) application and window title."""

    def __init__(self, on_event=None):
        self.on_event = on_event
        self._running = False
        self._prev_app: str | None = None
        self._prev_title: str | None = None
        self._app_enter_time: float = 0

    async def run(self):
        self._running = True
        self._app_enter_time = time.time()
        logger.info("ActivityMonitor started")

        while self._running:
            await asyncio.sleep(POLL_INTERVAL)
            try:
                app, title = _get_active_window()
            except Exception:
                continue

            if app is None:
                continue

            # App switch or title change within same app
            switched = app != self._prev_app
            title_changed = app == self._prev_app and title != self._prev_title

            if switched:
                now = time.time()
                if self._prev_app:
                    duration_s = round(now - self._app_enter_time, 1)
                    await self._emit("desktop.app.foreground", {
                        "app_name": self._prev_app,
                        "window_title": self._prev_title or "",
                        "duration_s": duration_s,
                    })
                self._prev_app = app
                self._prev_title = title
                self._app_enter_time = now
            elif title_changed:
                self._prev_title = title

    async def _emit(self, event_type: str, raw: dict):
        if self.on_event:
            await self.on_event({
                "event_type": event_type,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "raw": raw,
            })

    def stop(self):
        self._running = False


def _get_active_window() -> tuple[str | None, str | None]:
    """Return (app_name, window_title) for the frontmost window."""
    import platform
    system = platform.system()

    if system == "Darwin":
        script = (
            'tell application "System Events" to set frontApp to '
            'name of first application process whose frontmost is true\n'
            'set appName to frontApp\n'
            'tell process appName\n'
            '  set winTitle to ""\n'
            '  try\n'
            '    set winTitle to name of front window\n'
            '  end try\n'
            'end tell\n'
            'return appName & "|" & winTitle'
        )
        try:
            result = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True, text=True, timeout=3
            )
            if result.returncode == 0 and "|" in result.stdout:
                app, title = result.stdout.strip().split("|", 1)
                return app, title.strip() or None
        except Exception:
            pass
        return None, None

    elif system == "Linux":
        try:
            result = subprocess.run(
                ["xdotool", "getactivewindow", "getwindowname"],
                capture_output=True, text=True, timeout=3
            )
            if result.returncode == 0:
                return "Linux App", result.stdout.strip()
        except Exception:
            pass
        return None, None

    return None, None
