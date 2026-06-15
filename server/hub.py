from dataclasses import dataclass, field
from typing import Optional

from fastapi import WebSocket


@dataclass
class DevicePair:
    mobile: Optional[WebSocket] = None
    desktop: Optional[WebSocket] = None
    pending_mobile: list[dict] = field(default_factory=list)
    pending_desktop: list[dict] = field(default_factory=list)


class WsHub:
    def __init__(self):
        self.connections: dict[str, DevicePair] = {}

    def _get_or_create(self, user_id: str) -> DevicePair:
        if user_id not in self.connections:
            self.connections[user_id] = DevicePair()
        return self.connections[user_id]

    async def connect(self, user_id: str, device_type: str, ws: WebSocket) -> None:
        await ws.accept()
        pair = self._get_or_create(user_id)

        if device_type == "mobile":
            pair.mobile = ws
            while pair.pending_mobile:
                await ws.send_json(pair.pending_mobile.pop(0))
        elif device_type == "desktop":
            pair.desktop = ws
            while pair.pending_desktop:
                await ws.send_json(pair.pending_desktop.pop(0))

    async def disconnect(self, user_id: str, device_type: str) -> None:
        pair = self.connections.get(user_id)
        if not pair:
            return
        if device_type == "mobile":
            pair.mobile = None
        elif device_type == "desktop":
            pair.desktop = None

    async def relay_to_desktop(self, user_id: str, message: dict) -> bool:
        pair = self.connections.get(user_id)
        if not pair:
            return False
        if pair.desktop:
            await pair.desktop.send_json(message)
            return True
        else:
            pair.pending_desktop.append(message)
            return False

    async def relay_to_mobile(self, user_id: str, message: dict) -> bool:
        pair = self.connections.get(user_id)
        if not pair:
            return False
        if pair.mobile:
            await pair.mobile.send_json(message)
            return True
        else:
            pair.pending_mobile.append(message)
            return False

    def is_connected(self, user_id: str, device_type: str) -> bool:
        pair = self.connections.get(user_id)
        if not pair:
            return False
        if device_type == "mobile":
            return pair.mobile is not None
        return pair.desktop is not None
