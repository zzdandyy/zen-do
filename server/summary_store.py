"""Unified summary cache: DB-backed with in-memory hot reads.

Replaces the scattered _overview_cache and _insights_cache dicts with a single
LRU cache that falls back to DB event lookup on miss.
"""

import json
import logging
from collections import OrderedDict

logger = logging.getLogger(__name__)


class SummaryCache:
    """LRU memory cache with DB fallback for all summary types."""

    def __init__(self, store, max_hot: int = 32):
        self._store = store
        self._hot: OrderedDict[str, dict] = OrderedDict()
        self._max_hot = max_hot

    def _key(self, period: str, date: str) -> str:
        return f"{period}:{date}"

    async def get(self, user_id: str, period: str, date: str) -> dict | None:
        """Get cached summary, falling back to DB on miss."""
        key = self._key(period, date)
        if key in self._hot:
            self._hot.move_to_end(key)
            return self._hot[key]

        # DB fallback
        event_type = f"ai.summary.{period}"
        events = await self._store.query_latest_by_type(user_id, event_type, limit=10)
        for e in events:
            raw = e.get("raw_data", "{}")
            if isinstance(raw, str):
                try:
                    raw = json.loads(raw)
                except (json.JSONDecodeError, TypeError):
                    continue
            if raw.get("date") == date:
                # Only accept pipeline-generated events (have period + summary/overview)
                if raw.get("period") not in ("daily", "weekly", "monthly", "interval"):
                    continue
                if not raw.get("summary") and not raw.get("overview"):
                    continue
                self._set_hot(key, raw)
                return raw

        return None

    def put(self, period: str, date: str, data: dict) -> None:
        """Insert into cache."""
        self._set_hot(self._key(period, date), data)

    def invalidate(self, period: str, date: str) -> None:
        """Remove from cache (force next get() to hit DB)."""
        self._hot.pop(self._key(period, date), None)

    def get_overview(self, user_id: str, date: str) -> dict | None:
        """Convenience: get overview text + cards for a date."""
        # Try daily summary cache first
        key = self._key("daily", date)
        if key in self._hot:
            data = self._hot[key]
            return {
                "text": data.get("overview"),
                "cards": _build_cards(data.get("stats", {})),
            }

        # Also check stored events directly for overview content
        return None

    def get_insights(self, user_id: str, date: str) -> list | None:
        """Convenience: get insights list for a date."""
        key = self._key("daily", date)
        if key in self._hot:
            return self._hot[key].get("insights")
        return None

    def _set_hot(self, key: str, data: dict) -> None:
        if key in self._hot:
            self._hot.move_to_end(key)
        else:
            self._hot[key] = data
            if len(self._hot) > self._max_hot:
                self._hot.popitem(last=False)


def _build_cards(stats: dict) -> list[dict]:
    """Build stat cards from a stats dict."""
    cards = []
    for key, icon, label, unit in [
        ("steps", "footprints", "步数", "步"),
        ("coding_minutes", "code-2", "编码", "分钟"),
        ("total_spent", "shopping-bag", "消费", "元"),
        ("screen_minutes", "smartphone", "屏幕", "分钟"),
        ("notification_count", "bell", "通知", "条"),
        ("sleep_hours", "moon", "休息", "小时"),
    ]:
        value = stats.get(key, 0) + stats.get("nap_hours", 0) if key == "sleep_hours" else stats.get(key, 0)
        if isinstance(value, float):
            value = round(value, 1)
        cards.append({
            "key": key,
            "icon": icon,
            "label": label,
            "value": str(value) if unit != "元" else f"{value:.0f}",
            "unit": unit,
        })
    return cards
