"""
Test Desktop Agent components: HTTP server receiving hook events.
"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "desktop-agent"))

from config import Config
from http_server import HttpServer
from ws_client import WsClient


async def test_http_server():
    received = []

    async def on_event(event):
        received.append(event)
        print(f"  [http] received: {event['event_type']}")

    cfg = Config(http_port=19199)
    server = HttpServer(cfg, on_event=on_event)
    await server.start()

    # Simulate a git hook posting an event
    resp = await aiohttp_post("http://127.0.0.1:19199/event", {
        "event_type": "desktop.git.commit",
        "raw": {
            "repo": "/home/user/test-repo",
            "branch": "main",
            "message": "test commit"
        }
    })
    print(f"  [http] response: {resp}")

    assert len(received) == 1
    assert received[0]["event_type"] == "desktop.git.commit"
    assert received[0]["raw"]["message"] == "test commit"

    await server.stop()
    return True


async def aiohttp_post(url, data):
    import aiohttp
    async with aiohttp.ClientSession() as session:
        async with session.post(url, json=data) as resp:
            return await resp.json()


async def main():
    print("=== Desktop Agent Component Tests ===\n")

    print("[1] HTTP Server (hook receiver)")
    await test_http_server()
    print("  PASSED\n")

    print("=== All agent tests passed ===")


if __name__ == "__main__":
    asyncio.run(main())
