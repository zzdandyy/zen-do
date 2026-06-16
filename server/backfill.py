"""Backfill hourly + daily AI from raw events. Run once to rebuild AI data."""

import asyncio
import json
import sys
import uuid
from datetime import datetime, timedelta, timezone

sys.path.insert(0, ".")

from ai.hourly import generate_hourly_stats, hourly_result_to_dict
from ai.utils import LOCAL_TZ, utc_range_for_local_date
from config import Config
from models import Message, MsgType, Sender
from pipeline import generate_summary
from preprocessor import EventPreprocessor
from stats import compute_stats
from store import EventStore
from summary_store import SummaryCache

config = Config.load()
# Use actual DB path (config has Docker path /data/zendo.db)
import os
actual_db = os.getenv("ZENDO_DB_PATH", "/var/lib/docker/volumes/zen-do-data/_data/zendo.db")
store = EventStore(actual_db)
preprocessor = EventPreprocessor()
summary_cache = SummaryCache(store)

LOCAL_TZ = timezone(timedelta(hours=8))


async def backfill():
    await store.init()

    # Get all raw events
    # Get all raw events for the past 30 days
    from datetime import date
    end_date = (date.today() + timedelta(days=1)).isoformat()
    rows = await store.query_range_all(config.user_id, start="2026-06-01", end=end_date)

    # Filter to raw events only (no AI)
    raw = [r for r in rows if not r["event_type"].startswith("ai.")]
    print(f"Total raw events: {len(raw)}")

    # Group by Beijing hour
    by_hour: dict[tuple[str, int], list[dict]] = {}
    for r in raw:
        ts = r["timestamp"]
        try:
            dt = datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(LOCAL_TZ)
            key = (dt.strftime("%Y-%m-%d"), dt.hour)
            by_hour.setdefault(key, []).append(r)
        except:
            continue

    dates = sorted(set(k[0] for k in by_hour))
    print(f"Dates with data: {dates}")
    print(f"Hours with data: {len(by_hour)}")

    # Process each date's hours in order
    for date_str in dates:
        hours = sorted(h for d, h in by_hour if d == date_str)
        print(f"\n{'='*50}")
        print(f"Processing {date_str}: hours {hours}")

        prev_blocks: list[dict] = []

        # Process ALL 24 hours, not just hours with data
        for hour in range(24):
            events = by_hour.get((date_str, hour), [])
            raw_count = len(events)

            # Time window
            start = datetime.fromisoformat(f"{date_str}T{hour:02d}:00:00").replace(tzinfo=LOCAL_TZ)
            end = start + timedelta(hours=1, microseconds=-1)
            start_utc = start.astimezone(timezone.utc).isoformat()
            end_utc = end.astimezone(timezone.utc).isoformat()

            if raw_count == 0:
                # Truly empty hour (e.g. sleeping) — carry forward cumulative
                print(f"  H{hour:02d}: 0 events (empty block)")
                prev_cumulative = prev_blocks[-1].get("cumulative", {}) if prev_blocks else {}
                empty = HourlyResult(
                    date=date_str, hour=hour,
                    window_start=start_utc, window_end=end_utc,
                    event_count=0, noise_count=0,
                    hourly={"steps_delta": 0, "coding_minutes": 0, "git_commits": 0,
                            "notification_count": 0, "spent": 0.0, "screen_minutes": 0, "rest_minutes": 0},
                    cumulative=prev_cumulative,
                    narrative="", top_apps=[], git_commits=[],
                    important_notifications=[], browser_visits=[],
                    consumption_items=[], patterns=[],
                    raw_stats=compute_stats([]),
                )
                block = hourly_result_to_dict(empty)
            else:
                # Noise filter
                signal, noise_count = preprocessor._filter_noise(events)
                preprocessor._clear_buckets()

                if not signal:
                    print(f"  H{hour:02d}: {raw_count} raw → {noise_count} noise, 0 signal (skipping AI)")
                    prev_cumulative = prev_blocks[-1].get("cumulative", {}) if prev_blocks else {}
                    empty = HourlyResult(
                        date=date_str, hour=hour,
                        window_start=start_utc, window_end=end_utc,
                        event_count=0, noise_count=noise_count,
                        hourly={"steps_delta": 0, "coding_minutes": 0, "git_commits": 0,
                                "notification_count": 0, "spent": 0.0, "screen_minutes": 0, "rest_minutes": 0},
                        cumulative=prev_cumulative,
                        narrative="", top_apps=[], git_commits=[],
                        important_notifications=[], browser_visits=[],
                        consumption_items=[], patterns=[],
                        raw_stats=compute_stats([]),
                    )
                    block = hourly_result_to_dict(empty)
                else:
                    print(f"  H{hour:02d}: {raw_count} raw → {len(signal)} signal + {noise_count} noise → AI call...")
                    result = await generate_hourly_stats(
                    events=signal,
                    hour=hour,
                    date_str=date_str,
                    window_start=start_utc,
                    window_end=end_utc,
                    prev_blocks=prev_blocks,
                    signal_count=raw_count,
                    noise_count=noise_count,
                )
                if result is None:
                    print(f"    FAILED")
                    continue
                block = hourly_result_to_dict(result)
                print(f"    OK: {result.narrative[:80]}...")

            # Store — use a timestamp within the hour's UTC range
            # so date-based queries can find it
            event_ts = start.astimezone(timezone.utc)
            import uuid as _uuid
            msg = Message(
                msg_id=str(_uuid.uuid4()),
                msg_type=MsgType.EVENT,
                sender=Sender.SERVER,
                timestamp=event_ts.isoformat(),
                payload={
                    "event_id": str(_uuid.uuid4()),
                    "event_type": "ai.stats.hourly",
                    "timestamp": event_ts.isoformat(),
                    "raw": block,
                },
            )
            await store.insert(config.user_id, msg)
            prev_blocks.append(block)

        # After all hours done, generate daily summary
        if prev_blocks:
            print(f"\n  Generating daily summary for {date_str}...")
            result = await generate_summary(store, config.user_id, "daily", date_str, summary_cache)
            if result:
                print(f"  Daily OK: {len(result.get('summary', ''))} chars")
            else:
                print(f"  Daily FAILED")

    await store.close()
    print("\nDone!")


if __name__ == "__main__":
    asyncio.run(backfill())
