import logging
import subprocess
import threading
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
import pystray

logger = logging.getLogger(__name__)

CONFIG_PATH = Path.home() / ".zendo" / "agent.yaml"
WEB_UI_URL = "http://localhost:19199"


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Try to load a system font, fall back to default."""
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


def _create_icon(color: str = "#5B8DEF") -> Image.Image:
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    margin = 4
    draw.ellipse([margin, margin, 60, 60], fill=color)
    # "Z" letter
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
        self._icon = pystray.Icon(
            "zendo",
            _create_icon(),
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
        color = "#34C759" if connected else "#5B8DEF"
        self._icon.icon = _create_icon(color)
        self._icon.menu = self._build_menu(connected)

    def run(self):
        self._icon.run()

    def stop(self):
        self._icon.stop()
