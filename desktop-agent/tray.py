import logging
import threading

from PIL import Image, ImageDraw
import pystray

logger = logging.getLogger(__name__)


def _create_icon(color: str = "#4A90D9") -> Image.Image:
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse([8, 8, 56, 56], fill=color)
    return img


class Tray:
    def __init__(self, on_quit=None):
        self._icon = pystray.Icon(
            "zendo",
            _create_icon(),
            "Zendo Agent",
            menu=pystray.Menu(
                pystray.MenuItem("Connected", lambda: None, enabled=False),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Quit", self._quit),
            ),
        )
        self._on_quit = on_quit
        self._status_text = "Starting..."

    def _quit(self):
        if self._on_quit:
            self._on_quit()
        self._icon.stop()

    def set_status(self, connected: bool):
        color = "#34C759" if connected else "#8E8E93"
        self._icon.icon = _create_icon(color)
        text = "Connected" if connected else "Disconnected"
        self._icon.menu = pystray.Menu(
            pystray.MenuItem(text, lambda: None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", self._quit),
        )

    def run(self):
        self._icon.run()

    def stop(self):
        self._icon.stop()
