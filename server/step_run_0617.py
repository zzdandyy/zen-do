"""Step-by-step AI pipeline runner for 2026-06-17.

Runs each AI call individually, saving intermediate results so you can
inspect them before proceeding to the next step.

Usage:
    cd server && python step_run_0617.py

Steps:
    1. Sense Maker → state_timeline + key_events
    2. Insights → insights + cards
    3. Markdown → full daily report
"""

import asyncio
import json
import sys
from datetime import datetime, timezone, timedelta

from ai.client import call_llm, call_llm_json
from ai.sense_maker import run_sense_maker, _build_sense_maker_prompt, SENSE_MAKER_SYSTEM_PROMPT
from pipeline import (
    INSIGHTS_SYSTEM_PROMPT,
    MARKDOWN_DAILY_PROMPT,
    _build_fanout_data_prompt,
)
from stats import compute_stats
from store import EventStore

DB_PATH = "/var/lib/zen-do/zendo.db"
USER_ID = "default"
TARGET_DATE = "2026-06-17"
ZONE = timezone(timedelta(hours=8))

OUT_DIR = "/tmp/zen-do-0617"


def load_events(store: EventStore, date_str: str) -> list[dict]:
    """Load all raw events for a local date, excluding AI-generated ones."""
    # Build UTC range for the local date
    start_dt = datetime.fromisoformat(f"{date_str}T00:00:00").replace(tzinfo=ZONE)
    end_dt = datetime.fromisoformat(f"{date_str}T23:59:59").replace(tzinfo=ZONE)
    start_utc = start_dt.astimezone(timezone.utc).isoformat()
    end_utc = end_dt.astimezone(timezone.utc).isoformat()

    import sqlite3
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    rows = db.execute(
        "SELECT * FROM events WHERE user_id = ? AND timestamp >= ? AND timestamp <= ? ORDER BY timestamp",
        (USER_ID, start_utc, end_utc),
    ).fetchall()
    db.close()

    events = []
    for row in rows:
        d = dict(row)
        et = d.get("event_type", "")
        if et.startswith("ai.summary.") or et == "ai.stats.hourly":
            continue
        events.append(d)

    return events


def count_by_type(events: list[dict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for e in events:
        et = e.get("event_type", "unknown")
        counts[et] = counts.get(et, 0) + 1
    return dict(sorted(counts.items(), key=lambda x: -x[1]))


def save_json(path: str, data):
    with open(path, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"  → saved: {path}")


async def main():
    import os
    os.makedirs(OUT_DIR, exist_ok=True)

    store = EventStore(DB_PATH)
    await store.init()

    print("=" * 60)
    print(f"Step-by-step AI pipeline — {TARGET_DATE}")
    print("=" * 60)
    print()

    # ── Load events ──
    print("Loading events from DB...")
    events = load_events(store, TARGET_DATE)
    print(f"  Total raw events: {len(events)}")
    print()
    print("  Event type counts:")
    for et, n in count_by_type(events).items():
        print(f"    {et}: {n}")
    print()

    if not events:
        print("No events found. Aborting.")
        return

    # ── Mechanical stats ──
    print("Computing mechanical stats...")
    mech_stats = compute_stats(events)
    save_json(f"{OUT_DIR}/mech_stats.json", mech_stats)
    print(f"  steps={mech_stats.get('steps')}, coding={mech_stats.get('coding_minutes'):.0f}min, "
          f"screen={mech_stats.get('screen_minutes'):.0f}min, git={mech_stats.get('git_commits')}, "
          f"spent=¥{mech_stats.get('total_spent', 0):.2f}, sleep={mech_stats.get('sleep_hours')}h, "
          f"nap={mech_stats.get('nap_hours')}h")
    print()

    # ════════════════════════════════════════════════════════════════
    # STEP 1: Sense Maker
    # ════════════════════════════════════════════════════════════════
    print("=" * 60)
    print("STEP 1: Sense Maker → State Timeline + Key Events")
    print("=" * 60)
    input("Press Enter to run Sense Maker...")

    sense_result = await run_sense_maker(
        events=events,
        start_local="00:00",
        end_local="24:00",
        mechanical_stats=mech_stats,
        previous_timeline=None,
    )
    state_timeline = sense_result["state_timeline"]
    key_events = sense_result["key_events"]

    save_json(f"{OUT_DIR}/sense_maker.json", sense_result)

    print()
    print("── State Timeline ──")
    for seg in state_timeline:
        print(f"  {seg.get('time_range', '?')} | {seg.get('state_label', '?')} [{seg.get('confidence', '?')}]")
        for ev in seg.get("evidence", []):
            print(f"    · {ev}")

    print()
    print(f"── Key Events ({len(key_events)}) ──")
    for ke in key_events:
        print(f"  {ke.get('ts', '?')}: {ke.get('event', '?')}")
    print()

    input("Check results above. Press Enter to continue to Step 2 (Insights)...")

    # ════════════════════════════════════════════════════════════════
    # STEP 2: Insights + Cards
    # ════════════════════════════════════════════════════════════════
    print()
    print("=" * 60)
    print("STEP 2: Insights → Cards + Insights")
    print("=" * 60)

    fanout_data = _build_fanout_data_prompt(
        target_date=TARGET_DATE,
        state_timeline=state_timeline,
        key_events=key_events,
        mech_stats=mech_stats,
    )
    save_json(f"{OUT_DIR}/fanout_data.json", {"prompt": fanout_data})

    input("Press Enter to run Insights LLM...")

    insights_result = await call_llm_json(
        "请提取今天的洞察和卡片数据。\n\n" + fanout_data,
        system=INSIGHTS_SYSTEM_PROMPT,
    )
    if isinstance(insights_result, dict):
        insights_list = insights_result.get("insights", [])
        ai_cards = insights_result.get("cards", {})
    elif isinstance(insights_result, list):
        insights_list = insights_result
        ai_cards = {}
    else:
        insights_list = []
        ai_cards = {}

    save_json(f"{OUT_DIR}/insights.json", {"insights": insights_list, "cards": ai_cards})

    print()
    print("── Cards ──")
    for key, card in (ai_cards or {}).items():
        print(f"  {key}: {card}")
    print()
    print(f"── Insights ({len(insights_list)}) ──")
    for ins in insights_list:
        print(f"  [{ins.get('type', '?')}] [{ins.get('level', '?')}] {ins.get('title', '?')}")
        print(f"    {ins.get('detail', '?')}")
    print()

    input("Check results above. Press Enter to continue to Step 3 (Markdown)...")

    # ════════════════════════════════════════════════════════════════
    # STEP 3: Markdown
    # ════════════════════════════════════════════════════════════════
    print()
    print("=" * 60)
    print("STEP 3: Markdown → Full Daily Report")
    print("=" * 60)
    input("Press Enter to run Markdown LLM...")

    markdown_text = await call_llm(fanout_data, system=MARKDOWN_DAILY_PROMPT)

    # Strip code blocks
    text = markdown_text.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        if lines[-1].strip() == "```":
            lines = lines[1:-1]
        else:
            lines = lines[1:]
        text = "\n".join(lines)

    save_json(f"{OUT_DIR}/markdown.json", {"summary": text})
    with open(f"{OUT_DIR}/markdown.md", "w") as f:
        f.write(text)

    print()
    print("── Markdown Report ──")
    print(text)
    print()
    print(f"  → Full report saved: {OUT_DIR}/markdown.md")

    # ── Build complete unified result ──
    unified = {
        "date": TARGET_DATE,
        "period": "daily",
        "overview": "",
        "cards": ai_cards or {},
        "insights": insights_list or [],
        "summary": text or "",
        "stats": mech_stats,
        "state_timeline": state_timeline,
        "key_events": key_events,
        "event_count": len(events),
    }
    save_json(f"{OUT_DIR}/unified.json", unified)
    print(f"  → Complete unified result: {OUT_DIR}/unified.json")
    print()

    print("=" * 60)
    print("All 3 steps complete. Results in", OUT_DIR)
    print("=" * 60)

    await store.close()


if __name__ == "__main__":
    asyncio.run(main())
