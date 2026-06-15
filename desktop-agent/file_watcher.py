import asyncio
import fnmatch
import logging
import threading
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

logger = logging.getLogger(__name__)

FLUSH_INTERVAL = 60  # seconds between batched event emissions

# Patterns always excluded from file watching
ALWAYS_IGNORE = {
    ".git", "__pycache__", ".gradle", "node_modules", ".venv", "venv",
    ".idea", ".vscode", ".tox", ".mypy_cache", ".pytest_cache",
    "build", "dist", ".eggs", "*.egg-info",
}


def _load_gitignore(root: Path) -> list[tuple[str, bool]]:
    """Parse a .gitignore file and return (pattern, is_negation) pairs."""
    gf = root / ".gitignore"
    if not gf.is_file():
        return []
    patterns: list[tuple[str, bool]] = []
    for line in gf.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        negate = line.startswith("!")
        if negate:
            line = line[1:]
        if line.endswith("/"):
            line = line.rstrip("/") + "/*"
        patterns.append((line, negate))
    return patterns


def _matches(pattern: str, rel_path: str) -> bool:
    """Check if a relative path matches a gitignore-style pattern."""
    if pattern.startswith("/"):
        pattern = pattern[1:]
    if pattern == rel_path or fnmatch.fnmatch(rel_path, pattern):
        return True
    # pattern without / means match at any level
    if "/" not in pattern:
        for part in rel_path.split("/"):
            if fnmatch.fnmatch(part, pattern):
                return True
    # pattern/** matches everything under
    if pattern.endswith("/**"):
        base = pattern[:-3]
        if rel_path.startswith(base + "/") or rel_path == base:
            return True
    return False


class IgnoreFilter:
    """Filters file paths using built-in ignore patterns and .gitignore."""

    def __init__(self, watch_roots: list[Path]):
        self._roots = watch_roots
        self._patterns: dict[Path, list[tuple[str, bool]]] = {}
        for root in watch_roots:
            self._patterns[root] = _load_gitignore(root)

    def should_ignore(self, abs_path: str) -> bool:
        """Return True if the path should be excluded."""
        p = Path(abs_path)
        parts = p.parts
        # Check always-ignore dir names in any path segment
        for part in parts:
            for ign in ALWAYS_IGNORE:
                if fnmatch.fnmatch(part, ign):
                    return True
        # Check .gitignore patterns
        for root in self._roots:
            try:
                rel = str(Path(abs_path).relative_to(root))
            except ValueError:
                continue
            ignore = False
            for pattern, negate in self._patterns[root]:
                if _matches(pattern, rel) or _matches(pattern, rel + "/"):
                    ignore = not negate
            if ignore:
                return True
        return False


class FileWatcher:
    """Watches project directories and emits batched file edit events."""

    def __init__(self, watch_paths: list[str], on_event=None):
        self.watch_paths = [Path(p).expanduser() for p in watch_paths if Path(p).expanduser().exists()]
        self.on_event = on_event
        self._observer: Observer | None = None
        self._edits: dict[str, set[str]] = defaultdict(set)  # period_key -> set of file paths
        self._flush_task: asyncio.Task | None = None
        self._filter = IgnoreFilter(self.watch_paths)

    async def run(self):
        if not self.watch_paths:
            logger.warning("No valid watch paths, FileWatcher not started")
            return

        handler = _DebouncedHandler(self._on_file_change)
        self._observer = Observer()
        for p in self.watch_paths:
            self._observer.schedule(handler, str(p), recursive=True)
            logger.info(f"Watching: {p}")

        self._observer.start()
        self._flush_task = asyncio.create_task(self._flush_loop())
        logger.info(f"FileWatcher started ({len(self.watch_paths)} paths)")

    def _on_file_change(self, path: str):
        if self._filter.should_ignore(path):
            return
        period_key = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M")
        self._edits[period_key].add(path)

    async def _flush_loop(self):
        while True:
            await asyncio.sleep(FLUSH_INTERVAL)
            await self._flush()

    async def _flush(self):
        if not self._edits:
            return

        # take a snapshot and clear
        snapshot = dict(self._edits)
        self._edits.clear()

        for period_key, files in snapshot.items():
            if not files:
                continue
            if self.on_event:
                await self.on_event({
                    "event_type": "desktop.file.edit",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "raw": {
                        "period": period_key,
                        "files": sorted(files),
                        "count": len(files),
                    },
                })
            logger.debug(f"Flushed {len(files)} file edits for {period_key}")

    async def stop(self):
        if self._flush_task:
            self._flush_task.cancel()
        await self._flush()
        if self._observer:
            self._observer.stop()
            self._observer.join()


class _DebouncedHandler(FileSystemEventHandler):
    """Coalesces rapid write events on same file into one."""

    def __init__(self, callback):
        self.callback = callback
        self._seen: dict[str, float] = {}
        self._lock = threading.Lock()

    def on_modified(self, event):
        if event.is_directory:
            return
        path = event.src_path
        now = time.time()
        with self._lock:
            last = self._seen.get(path, 0)
            if now - last < 1.0:  # debounce: same file within 1s
                return
            self._seen[path] = now
        self.callback(path)
