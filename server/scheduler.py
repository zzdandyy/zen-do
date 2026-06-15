import asyncio
import logging
from datetime import datetime, time, timezone

logger = logging.getLogger(__name__)


class Scheduler:
    """Simple asyncio-based scheduler. No external dependencies."""

    def __init__(self):
        self._tasks: list[asyncio.Task] = []
        self._running = False

    def every_day(self, hour: int, minute: int, fn, name: str = ""):
        """Run fn() every day at the given hour:minute (local time)."""
        self._tasks.append(asyncio.create_task(
            self._daily_loop(hour, minute, fn, name)
        ))

    def every_hour(self, fn, name: str = ""):
        """Run fn() at the top of every hour."""
        self._tasks.append(asyncio.create_task(
            self._hourly_loop(fn, name)
        ))

    def every_interval(self, minutes: int, fn, name: str = ""):
        """Run fn() every `minutes` minutes, aligned to the clock."""
        self._tasks.append(asyncio.create_task(
            self._interval_loop(minutes, fn, name)
        ))

    async def _daily_loop(self, hour: int, minute: int, fn, name: str):
        label = name or fn.__name__
        while True:
            now = datetime.now()
            target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if target <= now:
                target = target.replace(day=now.day + 1)
            wait = (target - now).total_seconds()
            logger.info(f"[scheduler] {label} next run in {wait / 3600:.1f}h (at {target.strftime('%H:%M')})")
            await asyncio.sleep(wait)
            try:
                logger.info(f"[scheduler] Running {label}")
                await fn()
            except Exception as e:
                logger.error(f"[scheduler] {label} failed: {e}")

    async def _hourly_loop(self, fn, name: str):
        label = name or fn.__name__
        while True:
            now = datetime.now()
            next_hour = now.replace(minute=0, second=0, microsecond=0)
            if next_hour <= now:
                next_hour = next_hour.replace(hour=now.hour + 1)
            wait = (next_hour - now).total_seconds()
            await asyncio.sleep(min(wait, 3600))
            try:
                await fn()
            except Exception as e:
                logger.error(f"[scheduler] {label} failed: {e}")

    async def _interval_loop(self, minutes: int, fn, name: str):
        label = name or fn.__name__
        while True:
            now = datetime.now()
            mins_since_midnight = now.hour * 60 + now.minute
            next_boundary = ((mins_since_midnight // minutes) + 1) * minutes
            target_hour = (next_boundary // 60) % 24
            target_minute = next_boundary % 60
            target = now.replace(hour=target_hour, minute=target_minute, second=0, microsecond=0)
            if target <= now:
                target = target.replace(day=now.day + 1)
            wait = (target - now).total_seconds()
            logger.info(f"[scheduler] {label} next run in {wait / 60:.0f}m (at {target.strftime('%H:%M')})")
            await asyncio.sleep(wait)
            try:
                logger.info(f"[scheduler] Running {label}")
                await fn()
            except Exception as e:
                logger.error(f"[scheduler] {label} failed: {e}")

    def stop(self):
        for t in self._tasks:
            t.cancel()
