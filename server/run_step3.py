"""Step 3: Markdown Daily Report."""
import asyncio, json, os

from ai.client import call_llm
from pipeline import MARKDOWN_DAILY_PROMPT, _build_fanout_data_prompt

OUT_DIR = "/tmp/zen-do-0617"
TARGET_DATE = "2026-06-17"

with open(f"{OUT_DIR}/sense_maker.json") as f:
    sense = json.load(f)
with open(f"{OUT_DIR}/mech_stats.json") as f:
    mech_stats = json.load(f)

state_timeline = sense["state_timeline"]
key_events = sense["key_events"]

fanout_data = _build_fanout_data_prompt(
    target_date=TARGET_DATE,
    state_timeline=state_timeline,
    key_events=key_events,
    mech_stats=mech_stats,
)


async def main():
    print("=== STEP 3: Markdown Daily Report ===")
    print()
    text = await call_llm(fanout_data, system=MARKDOWN_DAILY_PROMPT)
    # Strip code blocks
    text = text.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        if lines[-1].strip() == "```":
            lines = lines[1:-1]
        else:
            lines = lines[1:]
        text = "\n".join(lines)

    with open(f"{OUT_DIR}/markdown.json", "w") as f:
        json.dump({"summary": text}, f, ensure_ascii=False, indent=2)
    with open(f"{OUT_DIR}/markdown.md", "w") as f:
        f.write(text)

    print(text)
    print()
    print("---")
    print(f"Saved to {OUT_DIR}/markdown.md")


asyncio.run(main())
