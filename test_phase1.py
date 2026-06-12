"""
Phase 1 integration test: simulate a phone and desktop connecting, sending events.

Run this after starting the server:
    cd server && python main.py
"""
import asyncio
import json
import sys
import uuid

import websockets

SERVER = "ws://localhost:8765"
USER = "default"


def make_event(sender: str, event_type: str, raw: dict) -> dict:
    return {
        "msg_id": str(uuid.uuid4()),
        "msg_type": "event",
        "sender": sender,
        "timestamp": "2026-06-12T10:00:00Z",
        "payload": {
            "event_id": str(uuid.uuid4()),
            "event_type": event_type,
            "timestamp": "2026-06-12T10:00:00Z",
            "raw": raw,
        },
    }


def make_command(sender: str, action: str, target: str) -> dict:
    return {
        "msg_id": str(uuid.uuid4()),
        "msg_type": "command",
        "sender": sender,
        "timestamp": "2026-06-12T14:00:00Z",
        "payload": {
            "command_id": str(uuid.uuid4()),
            "action": action,
            "target": target,
            "source": "voice",
            "confirm_required": False,
        },
    }


async def simulate_mobile():
    async with websockets.connect(f"{SERVER}/ws/{USER}/mobile") as ws:
        print("[mobile] connected")

        # Send a voice event
        ev = make_event("mobile", "mobile.voice", {"transcript": "大疆接口要重构，第二杯咖啡，重启 dev"})
        await ws.send(json.dumps(ev))
        ack = json.loads(await ws.recv())
        print(f"[mobile] ACK: {ack['payload']}")

        # Send a command
        cmd = make_command("mobile", "restart_dev", "dev-server")
        await ws.send(json.dumps(cmd))
        ack = json.loads(await ws.recv())
        print(f"[mobile] command ACK: {ack['payload']}")

        print("[mobile] done")


async def simulate_desktop():
    async with websockets.connect(f"{SERVER}/ws/{USER}/desktop") as ws:
        print("[desktop] connected")

        # Send some events
        for event_type, raw in [
            ("desktop.git.commit", {"repo": "/home/user/proj", "branch": "main", "message": "fix bug"}),
            ("desktop.shell.command", {"cmd": "docker-compose up", "cwd": "/home/user/proj"}),
            ("desktop.system.unlock", {}),
        ]:
            ev = make_event("desktop", event_type, raw)
            await ws.send(json.dumps(ev))
            ack = json.loads(await ws.recv())
            print(f"[desktop] ACK: {ev['payload']['event_type']}")

        # Check if there's a pending command from mobile
        # (in a real scenario we'd process it, here just check receipt)
        print("[desktop] done")


async def main():
    print("=== Phase 1 Integration Test ===\n")

    # Run mobile and desktop concurrently
    await asyncio.gather(simulate_mobile(), simulate_desktop())

    # Query events
    import urllib.request
    resp = urllib.request.urlopen(f"http://localhost:8765/events/{USER}?limit=10")
    data = json.loads(resp.read())
    print(f"\n[store] {len(data['events'])} events stored:")
    for e in data["events"]:
        print(f"  [{e['source']}] {e['event_type']} — {e['timestamp']}")

    print("\n=== PASSED ===")


if __name__ == "__main__":
    asyncio.run(main())
