import uuid
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class Sender(StrEnum):
    MOBILE = "mobile"
    DESKTOP = "desktop"
    SERVER = "server"


class MsgType(StrEnum):
    EVENT = "event"
    COMMAND = "command"
    COMMAND_RESULT = "command_result"
    ACK = "ack"
    HEARTBEAT = "heartbeat"


class Message(BaseModel):
    msg_id: str = ""
    msg_type: MsgType
    sender: Sender
    timestamp: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def create(cls, msg_type: MsgType, sender: Sender, payload: dict[str, Any]) -> "Message":
        return cls(
            msg_id=str(uuid.uuid4()),
            msg_type=msg_type,
            sender=sender,
            timestamp=datetime.now(timezone.utc).isoformat(),
            payload=payload,
        )
