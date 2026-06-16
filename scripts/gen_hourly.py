#!/usr/bin/env python3
"""Generate hourly AI blocks for a given date and hour range.

Usage:
  python3 scripts/gen_hourly.py 2026-06-15          # all 24 hours
  python3 scripts/gen_hourly.py 2026-06-15 8 12     # hours 8-11
  python3 scripts/gen_hourly.py 2026-06-15 14       # single hour 14
"""

import asyncio, json, sys, uuid
from datetime import datetime, timezone, timedelta

sys.path.insert(0, 'server')

from datetime import datetime as dt, timezone, timedelta
from store import EventStore
from preprocessor import EventPreprocessor
from stats import compute_stats
from ai.hourly import generate_hourly_stats, hourly_result_to_dict
from ai.utils import utc_range_for_local_hour
from models import Message, MsgType, Sender
from config import Config

DB = "/var/lib/docker/volumes/zen-do-data/_data/zendo.db"


async def _compute_sleep_stats(store, config, window_start: str, window_end: str) -> dict:
    """Compute sleep stats and prev_step_raw from extended window (18h back from window_start)."""
    ws = dt.fromisoformat(window_start.replace("Z", "+00:00"))
    sleep_start = (ws - timedelta(hours=18)).isoformat().replace("+00:00", "Z")
    sleep_end = (ws + timedelta(hours=3)).isoformat().replace("+00:00", "Z")  # +3h to catch unlock after window
    events = await store.query_range(config.user_id, start=sleep_start, end=sleep_end, limit=5000)
    # Extract last raw step reading before window_start for cross-boundary correction
    prev_step_raw = 0
    for e in sorted(events, key=lambda e: e.get("timestamp", "")):
        if e.get("event_type") == "android.sensor.steps" and e.get("timestamp", "") < window_start:
            try:
                raw = e.get("raw_data", "{}")
                if isinstance(raw, str):
                    raw = json.loads(raw)
                s = raw.get("cumulative_steps", 0)
                if isinstance(s, (int, float)):
                    prev_step_raw = int(s)
            except Exception:
                pass
    result = compute_stats(events)
    result["prev_step_raw"] = prev_step_raw
    return result


async def gen_hour(date_str: str, hour: int, store: EventStore,
                   preprocessor: EventPreprocessor, config: Config):
    """Generate hourly stats for a single hour."""
    start_utc, end_utc = utc_range_for_local_hour(date_str, hour)
    raw_events = await store.query_range_all(config.user_id, start_utc, end_utc)
    total = len(raw_events)

    # Get previous blocks for context (same date, earlier hours)
    prev_blocks = []
    for h in range(hour):
        s, e = utc_range_for_local_hour(date_str, h)
        rows = await store.query_range_all(config.user_id, s, e)
        for row in rows:
            if row.get("event_type") == "ai.stats.hourly":
                raw = row.get("raw_data", "{}")
                if isinstance(raw, str):
                    try: raw = json.loads(raw)
                    except: continue
                if raw.get("date") == date_str:
                    prev_blocks.append(raw)

    prev_cumulative = prev_blocks[-1].get("cumulative", {}) if prev_blocks else {}
    sleep_stats = await _compute_sleep_stats(store, config, start_utc, end_utc)

    print(f"\n{'='*50}")
    print(f"H{hour:02d}: {total} events", end="")

    if total == 0:
        print(" → empty block")
        empty_narrative = ""
        if sleep_stats.get("sleep_hours", 0) > 0 or sleep_stats.get("nap_hours", 0) > 0:
            empty_narrative = "睡眠中"
        empty = {
            "date": date_str, "hour": hour,
            "window": {"start": start_utc, "end": end_utc},
            "event_count": 0, "noise_count": 0,
            "hourly": {"steps_delta": 0, "coding_minutes": 0, "git_commits": 0,
                     "notification_count": 0, "spent": 0.0, "screen_minutes": 0, "rest_minutes": sleep_stats.get("sleep_hours", 0.0) * 60 + sleep_stats.get("nap_hours", 0.0) * 60},
            "cumulative": prev_cumulative,
            "narrative": empty_narrative, "top_apps": [], "git_commits": [],
            "important_notifications": [], "browser_visits": [],
            "consumption_items": [], "patterns": [],
            "raw_stats": {"sleep_hours": sleep_stats.get("sleep_hours", 0.0), "nap_hours": sleep_stats.get("nap_hours", 0.0),
                          "idle_segments": sleep_stats.get("idle_segments", [])},
        }
        event_ts = start_utc  # Use hour's UTC time, not now()
        msg = Message(
            msg_id=str(uuid.uuid4()), msg_type=MsgType.EVENT, sender=Sender.SERVER,
            timestamp=event_ts,
            payload={"event_id": str(uuid.uuid4()), "event_type": "ai.stats.hourly",
                     "timestamp": event_ts, "raw": empty},
        )
        await store.insert(config.user_id, msg)
        return empty

    # Filter and call AI
    signal, noise_count = preprocessor._filter_noise(raw_events)
    preprocessor._clear_buckets()

    print(f" → {len(signal)} signal + {noise_count} noise → AI call...")

    if not signal:
        print(f"  All noise, writing empty block")
        event_ts = start_utc
        empty_narrative = ""
        if sleep_stats.get("sleep_hours", 0) > 0 or sleep_stats.get("nap_hours", 0) > 0:
            empty_narrative = "睡眠中"
        empty = {
            "date": date_str, "hour": hour,
            "window": {"start": start_utc, "end": end_utc},
            "event_count": 0, "noise_count": noise_count,
            "hourly": {"steps_delta": 0, "coding_minutes": 0, "git_commits": 0,
                     "notification_count": 0, "spent": 0.0, "screen_minutes": 0,
                     "rest_minutes": sleep_stats.get("sleep_hours", 0.0) * 60 + sleep_stats.get("nap_hours", 0.0) * 60},
            "cumulative": prev_cumulative,
            "narrative": empty_narrative, "top_apps": [], "git_commits": [],
            "important_notifications": [], "browser_visits": [],
            "consumption_items": [], "patterns": [],
            "raw_stats": {"sleep_hours": sleep_stats.get("sleep_hours", 0.0), "nap_hours": sleep_stats.get("nap_hours", 0.0),
                          "idle_segments": sleep_stats.get("idle_segments", [])},
        }
        msg = Message(
            msg_id=str(uuid.uuid4()), msg_type=MsgType.EVENT, sender=Sender.SERVER,
            timestamp=event_ts,
            payload={"event_id": str(uuid.uuid4()), "event_type": "ai.stats.hourly",
                     "timestamp": event_ts, "raw": empty},
        )
        await store.insert(config.user_id, msg)
        return empty

    result = await generate_hourly_stats(
        events=signal, hour=hour, date_str=date_str,
        window_start=start_utc, window_end=end_utc,
        prev_blocks=prev_blocks, signal_count=total, noise_count=noise_count,
        sleep_stats=sleep_stats,
    )

    if result is None:
        print(f"  ❌ AI call FAILED")
        return None

    print(f"  ✅ narrative: '{result.narrative[:150]}'")
    print(f"     hourly: {json.dumps(result.hourly, ensure_ascii=False)}")
    print(f"     cumulative: {json.dumps(result.cumulative, ensure_ascii=False)}")
    if result.consumption_items:
        print(f"     🛒 consumption: {json.dumps(result.consumption_items, ensure_ascii=False)}")
    if result.important_notifications:
        print(f"     🔔 important ({len(result.important_notifications)}): {json.dumps(result.important_notifications[:3], ensure_ascii=False)}")
    if result.git_commits:
        print(f"     📝 git ({len(result.git_commits)}): {json.dumps(result.git_commits[:3], ensure_ascii=False)}")
    if result.patterns:
        print(f"     🔗 patterns: {json.dumps(result.patterns, ensure_ascii=False)}")

    data = hourly_result_to_dict(result)
    event_ts = start_utc  # Use hour's UTC time
    msg = Message(
        msg_id=str(uuid.uuid4()), msg_type=MsgType.EVENT, sender=Sender.SERVER,
        timestamp=event_ts,
        payload={"event_id": str(uuid.uuid4()), "event_type": "ai.stats.hourly",
                 "timestamp": event_ts, "raw": data},
    )
    await store.insert(config.user_id, msg)
    print(f"     💾 Stored")
    return data


async def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    date_str = sys.argv[1]
    start_hour = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    end_hour = int(sys.argv[3]) + 1 if len(sys.argv) > 3 else start_hour + 1

    store = EventStore(DB)
    await store.init()
    preprocessor = EventPreprocessor()
    config = Config.load()

    for hour in range(start_hour, min(end_hour, 24)):
        await gen_hour(date_str, hour, store, preprocessor, config)

    await store.close()
    print(f"\nDone: {date_str} H{start_hour:02d}-H{min(end_hour, 24)-1:02d}")


if __name__ == "__main__":
    asyncio.run(main())
