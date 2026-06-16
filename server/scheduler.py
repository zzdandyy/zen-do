import asyncio
import logging
from datetime import datetime, timezone, timedelta

logger = logging.getLogger(__name__)

LOCAL_TZ = timezone(timedelta(hours=8))  # Beijing time


class Scheduler:
    """Simple asyncio-based scheduler. All times are Beijing time (UTC+8)."""

    def __init__(self):
        self._tasks: list[asyncio.Task] = []
        self._running = False

    def every_day(
        self,
        hour: int,
        minute: int,
        fn,
        name: str = "",
        days_of_week: list[int] | None = None,
        days_of_month: list[int] | None = None,
    ):
        """Run fn() every day at the given Beijing hour:minute.

        Args:
            days_of_week: If set, only run on these weekdays (0=Monday...6=Sunday).
            days_of_month: If set, only run on these days of month (1-31).
        """
        self._tasks.append(asyncio.create_task(
            self._daily_loop(hour, minute, fn, name, days_of_week, days_of_month)
        ))

    def every_hour(self, fn, name: str = ""):
        """Run fn() at the top of every Beijing hour."""
        self._tasks.append(asyncio.create_task(
            self._hourly_loop(fn, name)
        ))

    def every_interval(self, minutes: int, fn, name: str = ""):
        """Run fn() every `minutes` minutes, aligned to the clock (Beijing time)."""
        self._tasks.append(asyncio.create_task(
            self._interval_loop(minutes, fn, name)
        ))

    def _now(self) -> datetime:
        """Current Beijing time."""
        return datetime.now(LOCAL_TZ)

    async def _daily_loop(self, hour: int, minute: int, fn, name: str,
                          days_of_week: list[int] | None = None,
                          days_of_month: list[int] | None = None):
        label = name or fn.__name__
        while True:
            now = self._now()
            target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if target <= now:
                target = target.replace(day=now.day + 1)
            wait = (target - now).total_seconds()
            logger.info(f"[scheduler] {label} next run in {wait / 3600:.1f}h (at BJ {target.strftime('%H:%M')})")
            await asyncio.sleep(wait)
            run_now = self._now()
            if days_of_week is not None and run_now.weekday() not in days_of_week:
                logger.info(f"[scheduler] {label} skipped (weekday {run_now.weekday()} not in {days_of_week})")
                continue
            if days_of_month is not None and run_now.day not in days_of_month:
                logger.info(f"[scheduler] {label} skipped (day {run_now.day} not in {days_of_month})")
                continue
            try:
                logger.info(f"[scheduler] Running {label}")
                await fn()
            except Exception as e:
                logger.error(f"[scheduler] {label} failed: {e}")

    async def _hourly_loop(self, fn, name: str):
        label = name or fn.__name__
        while True:
            now = self._now()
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
            now = self._now()
            mins_since_midnight = now.hour * 60 + now.minute
            next_boundary = ((mins_since_midnight // minutes) + 1) * minutes
            target_hour = (next_boundary // 60) % 24
            target_minute = next_boundary % 60
            target = now.replace(hour=target_hour, minute=target_minute, second=0, microsecond=0)
            if target <= now:
                target = target.replace(day=now.day + 1)
            wait = (target - now).total_seconds()
            logger.info(f"[scheduler] {label} next run in {wait / 60:.0f}m (at BJ {target.strftime('%H:%M')})")
            await asyncio.sleep(wait)
            try:
                logger.info(f"[scheduler] Running {label}")
                await fn()
            except Exception as e:
                logger.error(f"[scheduler] {label} failed: {e}")

    def stop(self):
        for t in self._tasks:
            t.cancel()
