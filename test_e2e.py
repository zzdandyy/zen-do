"""
End-to-end test: Git hook → Agent HTTP → WS → Server → SQLite.

Key: all subprocess calls must use asyncio to avoid blocking the event loop
while the HTTP server waits for hook callbacks.
"""
import asyncio
import json
import sys
import tempfile
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

import websockets

sys.path.insert(0, str(Path(__file__).parent / "desktop-agent"))

from config import Config
from http_server import HttpServer

SERVER_URL = "ws://localhost:8765"
USER = "default"
HTTP_PORT = 19201


def wrap_event(ev: dict) -> dict:
    """Wrap a raw event dict into a server-compatible Message envelope."""
    return {
        "msg_id": str(uuid.uuid4()),
        "msg_type": "event",
        "sender": "desktop",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "payload": {
            "event_id": str(uuid.uuid4()),
            "event_type": ev["event_type"],
            "timestamp": ev.get("timestamp", datetime.now(timezone.utc).isoformat()),
            "raw": ev.get("raw", {}),
        },
    }


async def run(*args, **kwargs):
    """asyncio subprocess wrapper."""
    proc = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        **kwargs,
    )
    stdout, stderr = await proc.communicate()
    return proc.returncode, stdout.decode(), stderr.decode()


async def test_git_hook_flow():
    cfg = Config(http_port=HTTP_PORT)
    received = []

    async def on_local_hook(event):
        received.append(event)

    # Start Agent HTTP server
    http = HttpServer(cfg, on_event=on_local_hook)
    await http.start()
    print("  HTTP server started")

    # Connect desktop WS to server
    async with websockets.connect(f"{SERVER_URL}/ws/{USER}/desktop") as ws:
        print("  Desktop WS connected")

        with tempfile.TemporaryDirectory() as tmpdir:
            repo = Path(tmpdir) / "test-repo"
            repo.mkdir()

            await run("git", "init", "-b", "main", str(repo))
            await run("git", "-C", str(repo), "config", "user.email", "test@zendo.dev")
            await run("git", "-C", str(repo), "config", "user.name", "Zendo Test")

            # Write post-commit hook
            hook = repo / ".git" / "hooks" / "post-commit"
            hook.write_text(f"""#!/bin/bash
curl -s -X POST http://localhost:{HTTP_PORT}/event \\
  -H "Content-Type: application/json" \\
  -d '{{"event_type": "desktop.git.commit", "raw": {{"repo": "'"$(git rev-parse --show-toplevel)"'", "branch": "'"$(git rev-parse --abbrev-ref HEAD)"'", "message": "'"$(git log -1 --format=%B HEAD | tr '\\n' ' ' | sed 's/\"/\\\\\\\\"/g')"'"}}}}' &
""")
            hook.chmod(0o755)

            # Make a commit (async!)
            (repo / "README.md").write_text("# Test Repo")
            await run("git", "-C", str(repo), "add", ".")
            code, out, err = await run("git", "-C", str(repo), "commit", "-m", "test: initial commit")
            print(f"  Commit: {out.strip()}")

            # Let hook → HTTP → received propagate
            await asyncio.sleep(2)

            print(f"  Events received by HTTP: {len(received)}")
            for ev in received:
                print(f"    [{ev['event_type']}] {ev.get('raw', {}).get('message', '')[:60]}")

            assert len(received) >= 1, "No events captured by HTTP server"

            # Forward each event to server via WS (wrapped in Message format)
            for ev in received:
                msg = wrap_event(ev)
                await ws.send(json.dumps(msg))
                ack = json.loads(await ws.recv())
                assert ack["msg_type"] == "ack", f"Expected ack, got {ack['msg_type']}"
            print("  Events forwarded to server")

    await http.stop()

    # Query server REST API
    resp = urllib.request.urlopen(f"http://localhost:8765/events/{USER}?limit=10")
    data = json.loads(resp.read())
    server_events = data["events"]
    git_events = [e for e in server_events if e["event_type"] == "desktop.git.commit"]
    print(f"  Server git events: {len(git_events)}")
    assert len(git_events) >= 1, "No git events stored in server"

    print("  PASSED")


async def main():
    print("=== End-to-End Test ===\n")
    print("[E2E] Git commit → Hook → Agent HTTP → WS → Server → SQLite\n")
    await test_git_hook_flow()
    print("\n=== E2E test passed ===")


if __name__ == "__main__":
    asyncio.run(main())
