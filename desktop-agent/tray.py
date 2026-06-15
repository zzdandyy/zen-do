import logging
import subprocess
import sys
import threading
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
import pystray

logger = logging.getLogger(__name__)

CONFIG_PATH = Path.home() / ".zendo" / "agent.yaml"
WEB_UI_URL = "http://localhost:19199"


def _icon_path() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "Zendo.icns"
    return Path(__file__).parent / "Zendo.icns"


def _load_tray_icon() -> Image.Image:
    path = _icon_path()
    try:
        img = Image.open(path)
        # .icns sizes are (w, h, scale) tuples; pick best size for menu bar
        sizes = getattr(img, "info", {}).get("sizes", [])
        if sizes:
            widths = sorted(set(s[0] for s in sizes))
            # macOS menu bar icon looks best at 32–44px for Retina
            target = next((w for w in widths if w >= 32), max(widths))
        else:
            target = img.width
        return img.resize((target, target), Image.LANCZOS)
    except Exception:
        logger.warning("Failed to load Zendo.icns, falling back to generated icon")
        return _generate_icon()


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    font_paths = [
        "/System/Library/Fonts/Helvetica.ttc",
        "/System/Library/Fonts/SFNSDisplay.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    ]
    for path in font_paths:
        try:
            return ImageFont.truetype(path, size)
        except (OSError, IOError):
            continue
    try:
        return ImageFont.truetype("Helvetica", size)
    except (OSError, IOError):
        return ImageFont.load_default()


def _generate_icon() -> Image.Image:
    """Fallback: programmatic icon."""
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    margin = 4
    draw.ellipse([margin, margin, 60, 60], fill="#5B8DEF")
    font = _load_font(36)
    bbox = draw.textbbox((0, 0), "Z", font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    x = (64 - tw) / 2 - bbox[0]
    y = (64 - th) / 2 - bbox[1] - 1
    draw.text((x, y), "Z", fill="#FFFFFF", font=font)
    return img


class Tray:
    def __init__(self, on_quit=None):
        self._base_icon = _load_tray_icon()
        self._icon = pystray.Icon(
            "zendo",
            self._base_icon,
            "Zendo Agent",
            menu=self._build_menu(False),
        )
        self._on_quit = on_quit

    def _build_menu(self, connected: bool) -> pystray.Menu:
        status_text = "Connected" if connected else "Disconnected"
        return pystray.Menu(
            pystray.MenuItem("Open Web UI", self._open_web_ui),
            pystray.MenuItem("Edit Config", self._edit_config),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(status_text, lambda: None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", self._quit),
        )

    def _open_web_ui(self):
        try:
            subprocess.Popen(["open", WEB_UI_URL])
        except Exception as e:
            logger.warning(f"Failed to open web UI: {e}")

    def _edit_config(self):
        try:
            subprocess.Popen(["open", str(CONFIG_PATH)])
        except Exception as e:
            logger.warning(f"Failed to open config: {e}")

    def _quit(self):
        if self._on_quit:
            self._on_quit()
        self._icon.stop()

    def set_status(self, connected: bool):
        self._icon.icon = self._base_icon
        self._icon.menu = self._build_menu(connected)

    def run(self):
        self._icon.run()

    def stop(self):
        self._icon.stop()
