import asyncio
import json
import logging
import platform
import re
import subprocess
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

POLL_INTERVAL = 15  # seconds — main loop


class SystemMonitor:
    """Monitors WiFi SSID, CPU/RAM, Bluetooth devices, USB, and audio playback."""

    def __init__(self, on_event=None):
        self.on_event = on_event
        self._running = False
        self._prev_wifi: str | None = None
        self._prev_bluetooth: str = ""
        self._prev_usb: str = ""
        self._prev_audio: str = ""
        self._prev_cpu: float = -1.0
        self._prev_mem: float = -1.0
        self._last_stats_emit: float = 0.0  # monotonic timestamp of last emit

    async def run(self):
        self._running = True
        logger.info("SystemMonitor started")

        while self._running:
            await asyncio.sleep(POLL_INTERVAL)
            try:
                await self._check_wifi()
            except Exception as e:
                logger.debug(f"WiFi check failed: {e}")
            try:
                await self._check_system_stats()
            except Exception as e:
                logger.debug(f"System stats failed: {e}")
            try:
                await self._check_bluetooth()
            except Exception as e:
                logger.debug(f"Bluetooth check failed: {e}")
            try:
                await self._check_usb()
            except Exception as e:
                logger.debug(f"USB check failed: {e}")
            try:
                await self._check_audio()
            except Exception as e:
                logger.debug(f"Audio check failed: {e}")

    async def _emit(self, event_type: str, raw: dict):
        if self.on_event:
            await self.on_event({
                "event_type": event_type,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "raw": raw,
            })

    # ── WiFi ──────────────────────────────────────

    async def _check_wifi(self):
        system = platform.system()
        if system == "Darwin":
            try:
                result = subprocess.run(
                    ["networksetup", "-getairportnetwork", "en0"],
                    capture_output=True, text=True, timeout=5
                )
                m = re.search(r"Current Wi-Fi Network: (.+)", result.stdout)
                ssid = m.group(1).strip() if m else None
            except Exception:
                ssid = None
        elif system == "Linux":
            try:
                result = subprocess.run(
                    ["nmcli", "-t", "-f", "active,ssid", "dev", "wifi"],
                    capture_output=True, text=True, timeout=5
                )
                m = re.search(r"^yes:(.+)", result.stdout, re.MULTILINE)
                ssid = m.group(1).strip() if m else None
            except Exception:
                ssid = None
        else:
            return

        if ssid != self._prev_wifi:
            prev = self._prev_wifi
            self._prev_wifi = ssid
            if ssid:
                await self._emit("desktop.network.wifi_connected", {"ssid": ssid})
            elif prev:  # was connected, now disconnected
                await self._emit("desktop.network.wifi_disconnected", {})

    # ── CPU / RAM ────────────────────────────────

    async def _check_system_stats(self):
        system = platform.system()
        if system == "Darwin":
            cpu = _get_cpu_macos()
            mem = _get_ram_macos()
        elif system == "Linux":
            cpu = _get_cpu_linux()
            mem = _get_ram_linux()
        else:
            return

        # Only emit on significant change (>20% CPU diff) or after 10 minutes
        import time as _time
        now = _time.monotonic()
        cpu_changed = abs(cpu - self._prev_cpu) > 20
        mem_changed = abs(mem - self._prev_mem) > 5
        time_elapsed = now - self._last_stats_emit > 600  # 10 min

        if cpu_changed or mem_changed or time_elapsed:
            self._prev_cpu = cpu
            self._prev_mem = mem
            self._last_stats_emit = now
            await self._emit("desktop.system.stats", {
                "cpu_percent": cpu,
                "memory_percent": mem,
            })

    # ── Bluetooth ─────────────────────────────────

    async def _check_bluetooth(self):
        system = platform.system()
        devices_json = ""
        if system == "Darwin":
            devices_json = _get_bluetooth_macos()
        elif system == "Linux":
            devices_json = _get_bluetooth_linux()

        if devices_json and devices_json != self._prev_bluetooth:
            self._prev_bluetooth = devices_json
            devices = json.loads(devices_json)
            await self._emit("desktop.bluetooth.devices", {
                "devices": devices,
                "device_count": len(devices),
            })

    # ── USB ───────────────────────────────────────

    async def _check_usb(self):
        system = platform.system()
        devices_json = ""
        if system == "Darwin":
            devices_json = _get_usb_macos()
        elif system == "Linux":
            devices_json = _get_usb_linux()

        if devices_json and devices_json != self._prev_usb:
            self._prev_usb = devices_json
            devices = json.loads(devices_json)
            await self._emit("desktop.usb.devices", {
                "devices": devices,
                "device_count": len(devices),
            })

    # ── Audio ─────────────────────────────────────

    async def _check_audio(self):
        system = platform.system()
        state_json = ""
        if system == "Darwin":
            state_json = _get_audio_macos()
        elif system == "Linux":
            state_json = _get_audio_linux()

        if state_json and state_json != self._prev_audio:
            self._prev_audio = state_json
            state = json.loads(state_json)
            await self._emit("desktop.media.playback", state)

    def stop(self):
        self._running = False


# ─── macOS helpers ────────────────────────────────

def _get_cpu_macos() -> float:
    try:
        result = subprocess.run(
            ["top", "-l", "1", "-n", "0"],
            capture_output=True, text=True, timeout=5
        )
        m = re.search(r"CPU usage:.*?(\d+\.?\d*)% user", result.stdout)
        if m:
            user = float(m.group(1))
            m2 = re.search(r"(\d+\.?\d*)% sys", result.stdout)
            sys_cpu = float(m2.group(1)) if m2 else 0
            return round(user + sys_cpu, 1)
    except Exception:
        pass
    return -1.0


def _get_ram_macos() -> float:
    try:
        result = subprocess.run(
            ["vm_stat"],
            capture_output=True, text=True, timeout=5
        )
        page_size = 4096
        m = re.search(r"page size of (\d+) bytes", result.stdout)
        if m:
            page_size = int(m.group(1))
        free = _vm_stat_value(result.stdout, "Pages free")
        active = _vm_stat_value(result.stdout, "Pages active")
        inactive = _vm_stat_value(result.stdout, "Pages inactive")
        wired = _vm_stat_value(result.stdout, "Pages wired down")
        used = (active + wired) * page_size
        total = (free + active + inactive + wired) * page_size
        if total > 0:
            return round(used / total * 100, 1)
    except Exception:
        pass
    return -1.0


def _vm_stat_value(output: str, key: str) -> int:
    m = re.search(rf"{re.escape(key)}:\s+(\d+)", output)
    return int(m.group(1)) if m else 0


def _get_bluetooth_macos() -> str:
    try:
        result = subprocess.run(
            ["system_profiler", "SPBluetoothDataType", "-json"],
            capture_output=True, text=True, timeout=10
        )
        data = json.loads(result.stdout)
        devices = []
        bt_list = data.get("SPBluetoothDataType", [])
        for item in bt_list:
            connected = item.get("device_connected", [])
            for d in connected:
                devices.append({
                    "name": d.get("device_minorType", ""),
                    "address": d.get("device_address", ""),
                })
        return json.dumps(devices, sort_keys=True)
    except Exception:
        return ""


def _get_usb_macos() -> str:
    try:
        result = subprocess.run(
            ["system_profiler", "SPUSBDataType", "-json"],
            capture_output=True, text=True, timeout=10
        )
        data = json.loads(result.stdout)
        devices = []

        def _extract(obj, parent=""):
            if isinstance(obj, list):
                for item in obj:
                    _extract(item, parent)
            elif isinstance(obj, dict):
                name = obj.get("_name", "")
                if name:
                    full = f"{parent}/{name}" if parent else name
                    devices.append({
                        "name": name,
                        "vendor": obj.get("manufacturer", ""),
                        "serial": obj.get("serial_num", ""),
                    })
                items = obj.get("_items", [])
                if items:
                    _extract(items, name)

        _extract(data.get("SPUSBDataType", []))
        return json.dumps(devices, sort_keys=True)
    except Exception:
        return ""


def _get_audio_macos() -> str:
    """Check currently playing track via Music / Spotify AppleScript."""
    script = (
        'set output to ""\n'
        'if application "Music" is running then\n'
        '  tell application "Music"\n'
        '    if player state is playing then\n'
        '      set output to "Music|" & (name of current track) & '
        '"|" & (artist of current track) & "|" & (player position)\n'
        '    end if\n'
        '  end tell\n'
        'end if\n'
        'if output is "" and application "Spotify" is running then\n'
        '  tell application "Spotify"\n'
        '    if player state is playing then\n'
        '      set output to "Spotify|" & (name of current track) & '
        '"|" & (artist of current track) & "|" & (player position)\n'
        '    end if\n'
        '  end tell\n'
        'end if\n'
        'return output'
    )
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True, text=True, timeout=5
        )
        line = result.stdout.strip()
        if line:
            parts = line.split("|", 3)
            if len(parts) >= 4:
                return json.dumps({
                    "source": parts[0],
                    "title": parts[1],
                    "artist": parts[2],
                    "position_s": round(float(parts[3])),
                })
    except Exception:
        pass
    return ""


# ─── Linux helpers ────────────────────────────────

def _get_cpu_linux() -> float:
    try:
        result = subprocess.run(
            ["top", "-bn1"],
            capture_output=True, text=True, timeout=5
        )
        m = re.search(r"(\d+\.?\d*) id", result.stdout)
        if m:
            return round(100 - float(m.group(1)), 1)
    except Exception:
        pass
    return -1.0


def _get_ram_linux() -> float:
    try:
        result = subprocess.run(
            ["free"],
            capture_output=True, text=True, timeout=5
        )
        m = re.search(r"Mem:\s+\d+\s+(\d+)\s+(\d+)", result.stdout)
        if m:
            used = int(m.group(1))
            total = int(m.group(1)) + int(m.group(2))
            if total > 0:
                return round(used / total * 100, 1)
    except Exception:
        pass
    return -1.0


def _get_bluetooth_linux() -> str:
    try:
        result = subprocess.run(
            ["bluetoothctl", "devices", "Connected"],
            capture_output=True, text=True, timeout=5
        )
        devices = []
        for line in result.stdout.splitlines():
            m = re.match(r"Device (\S+) (.+)", line)
            if m:
                devices.append({"address": m.group(1), "name": m.group(2)})
        return json.dumps(devices, sort_keys=True)
    except Exception:
        return ""


def _get_usb_linux() -> str:
    try:
        result = subprocess.run(
            ["lsusb"],
            capture_output=True, text=True, timeout=5
        )
        devices = []
        for line in result.stdout.splitlines():
            m = re.match(r"Bus \d+ Device \d+: ID (\S+) (.+)", line)
            if m:
                devices.append({"id": m.group(1), "name": m.group(2)})
        return json.dumps(devices, sort_keys=True)
    except Exception:
        return ""


def _get_audio_linux() -> str:
    # Try playerctl for MPRIS-compatible players
    try:
        result = subprocess.run(
            ["playerctl", "metadata", "--format",
             '{{playerInstance}}|{{xesam:title}}|{{xesam:artist}}|{{position}}'],
            capture_output=True, text=True, timeout=3
        )
        line = result.stdout.strip()
        if line:
            parts = line.split("|", 3)
            if len(parts) >= 4:
                pos = int(parts[3]) // 1_000_000 if parts[3].isdigit() else 0
                return json.dumps({
                    "source": parts[0],
                    "title": parts[1],
                    "artist": parts[2],
                    "position_s": pos,
                })
    except Exception:
        pass
    return ""
