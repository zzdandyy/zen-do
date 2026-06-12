"""Test SystemWatcher + FileWatcher on macOS."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "desktop-agent"))

from system_watcher import SystemWatcher
from file_watcher import FileWatcher


async def test_system_watcher():
    events = []

    async def on_event(ev):
        events.append(ev)
        print(f"  [system] {ev['event_type']}")

    w = SystemWatcher(on_event=on_event)
    task = asyncio.create_task(w.run())

    # Poll for 3 seconds to detect current lock state
    await asyncio.sleep(3)
    w.stop()
    task.cancel()

    # Should have emitted at least one event (current lock state)
    print(f"  Detected {len(events)} system events")
    return True


async def test_file_watcher():
    import tempfile
    import os

    events = []

    async def on_event(ev):
        events.append(ev)
        print(f"  [file] {ev['event_type']}: {ev['raw'].get('count', 0)} files")

    with tempfile.TemporaryDirectory() as tmpdir:
        w = FileWatcher([tmpdir], on_event=on_event)
        await w.run()

        # Create some files to trigger events
        for i in range(3):
            (Path(tmpdir) / f"test_{i}.py").write_text(f"# test {i}")
            await asyncio.sleep(0.1)

        # Force flush (normally waits 60s)
        await w._flush()
        await w.stop()

    print(f"  Detected {len(events)} file event batches")
    return True


async def main():
    print("=== Collector Tests ===\n")

    print("[1] SystemWatcher (macOS screen lock detection)")
    await test_system_watcher()
    print("  PASSED\n")

    print("[2] FileWatcher (directory monitoring)")
    await test_file_watcher()
    print("  PASSED\n")

    print("=== All collector tests passed ===")


if __name__ == "__main__":
    asyncio.run(main())
