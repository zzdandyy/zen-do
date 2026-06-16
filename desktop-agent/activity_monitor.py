import asyncio
import logging
import subprocess
import time
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

POLL_INTERVAL = 2  # seconds


def _detect_ide(app_name: str, window_title: str) -> dict:
    """Detect IDE/editor type and extract project name from window title."""
    if not window_title:
        return {}

    # VS Code / Cursor / Windsurf — title format: "file.py — project" or "project — file.py - Visual Studio Code"
    if app_name in ("Code", "Visual Studio Code", "Cursor", "Windsurf"):
        result = {"ide_name": app_name}
        if " — " in window_title:
            parts = window_title.split(" — ")
            if len(parts) >= 2:
                # Last part after " — " is usually the project (without "- Visual Studio Code" suffix)
                result["ide_project"] = parts[-1].removesuffix(" - Visual Studio Code").removesuffix(" (Workspace)").strip()
        return result

    # JetBrains IDEs — title format: "file.kt – project – IntelliJ IDEA" (en-dash)
    # The en-dash can be – or — (em-dash), normalize
    if app_name in ("IntelliJ IDEA", "Android Studio", "PyCharm", "WebStorm", "GoLand", "CLion", "Rider", "PhpStorm", "RubyMine", "DataGrip"):
        result = {"ide_name": app_name}
        sep = "–" if "–" in window_title else " — " if " — " in window_title else None
        if sep and sep in window_title:
            parts = window_title.split(sep)
            # Format: [file] – [project] – [app_name]
            # or: [project] – [file] – [app_name]
            if len(parts) >= 3:
                result["ide_project"] = parts[-2].strip()
            elif len(parts) >= 2:
                result["ide_project"] = parts[-1].strip()
        return result

    return {}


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
                    data = {
                        "app_name": self._prev_app,
                        "window_title": self._prev_title or "",
                        "duration_s": duration_s,
                    }
                    data.update(_detect_ide(self._prev_app, self._prev_title or ""))
                    await self._emit("desktop.app.foreground", data)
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


def _get_window_title_for_pid(pid: int) -> str | None:
    """Get window title for the frontmost window of a given PID using CGWindowList."""
    import ctypes
    import ctypes.util

    cg = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreGraphics") or
                                  "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    cg.CGWindowListCopyWindowInfo.restype = ctypes.c_void_p
    cg.CGWindowListCopyWindowInfo.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
    cg.CFArrayGetCount.restype = ctypes.c_long
    cg.CFArrayGetCount.argtypes = [ctypes.c_void_p]
    cg.CFArrayGetValueAtIndex.restype = ctypes.c_void_p
    cg.CFArrayGetValueAtIndex.argtypes = [ctypes.c_void_p, ctypes.c_long]
    cg.CFDictionaryGetValue.restype = ctypes.c_void_p
    cg.CFDictionaryGetValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    cg.CFStringGetCString.restype = ctypes.c_bool
    cg.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
    cg.CFStringCreateWithCString.restype = ctypes.c_void_p
    cg.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
    cg.CFRelease.restype = None
    cg.CFRelease.argtypes = [ctypes.c_void_p]
    cg.CFGetTypeID.restype = ctypes.c_ulong
    cg.CFGetTypeID.argtypes = [ctypes.c_void_p]
    cg.CFStringGetTypeID.restype = ctypes.c_ulong
    cg.CFNumberGetTypeID.restype = ctypes.c_ulong
    cg.CFNumberGetValue.restype = ctypes.c_bool
    cg.CFNumberGetValue.argtypes = [ctypes.c_void_p, ctypes.c_long, ctypes.c_void_p]
    kCFStringEncodingUTF8 = 0x08000100
    kCFNumberSInt32Type = 3

    def _cfstring(d, key_bytes):
        key = cg.CFStringCreateWithCString(None, key_bytes, kCFStringEncodingUTF8)
        val = cg.CFDictionaryGetValue(d, key)
        cg.CFRelease(key)
        if val and cg.CFGetTypeID(val) == cg.CFStringGetTypeID():
            buf = ctypes.create_string_buffer(256)
            if cg.CFStringGetCString(val, buf, 256, kCFStringEncodingUTF8):
                return buf.value.decode('utf-8', errors='replace')
        return None

    def _cfint(d, key_bytes):
        key = cg.CFStringCreateWithCString(None, key_bytes, kCFStringEncodingUTF8)
        val = cg.CFDictionaryGetValue(d, key)
        cg.CFRelease(key)
        if val and cg.CFGetTypeID(val) == cg.CFNumberGetTypeID():
            n = ctypes.c_int32()
            if cg.CFNumberGetValue(val, kCFNumberSInt32Type, ctypes.byref(n)):
                return n.value
        return None

    arr = cg.CGWindowListCopyWindowInfo(0x10, 0)
    if not arr:
        return None
    count = cg.CFArrayGetCount(arr)
    for i in range(min(count, 50)):
        d = cg.CFArrayGetValueAtIndex(arr, i)
        layer = _cfint(d, b"kCGWindowLayer")
        if layer is not None and layer != 0:
            continue
        owner_pid = _cfint(d, b"kCGWindowOwnerPID")
        if owner_pid != pid:
            continue
        name = _cfstring(d, b"kCGWindowName")
        cg.CFRelease(arr)
        return name
    cg.CFRelease(arr)
    return None


def _get_active_window() -> tuple[str | None, str | None]:
    """Return (app_name, window_title) for the frontmost window."""
    import platform
    system = platform.system()

    if system == "Darwin":
        try:
            from AppKit import NSWorkspace

            workspace = NSWorkspace.sharedWorkspace()
            front_app = workspace.frontmostApplication()
            app_name = front_app.localizedName()
            pid = front_app.processIdentifier()

            # Try CGWindowList for window title (filtered by frontmost app's PID)
            title = _get_window_title_for_pid(pid)
            return app_name, title
        except Exception as e:
            logger.warning(f"NSWorkspace failed: {e}")

        # Fallback: osascript (requires Accessibility permissions)
        try:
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
            # Get window class (actual app name) and title
            active_id = subprocess.run(
                ["xdotool", "getactivewindow"],
                capture_output=True, text=True, timeout=2
            )
            if active_id.returncode != 0 or not active_id.stdout.strip():
                return None, None
            wid = active_id.stdout.strip()

            # Get window title
            title_result = subprocess.run(
                ["xdotool", "getwindowname", wid],
                capture_output=True, text=True, timeout=2
            )
            title = title_result.stdout.strip() if title_result.returncode == 0 else ""

            # Get window class (WM_CLASS) — this is the real app name
            class_result = subprocess.run(
                ["xprop", "-id", wid, "WM_CLASS"],
                capture_output=True, text=True, timeout=2
            )
            app = "Linux App"
            if class_result.returncode == 0:
                # Output format: WM_CLASS(STRING) = "instance", "class"
                # The second quoted string is the app class
                import re
                match = re.search(r'WM_CLASS.*"([^"]*)",\s*"([^"]*)"', class_result.stdout)
                if match:
                    app = match.group(2) or match.group(1) or app

            if title:
                return app, title
        except Exception:
            pass
        return None, None

    return None, None
