"""
Test AI pipeline: voice parsing + daily summarization.

If ANTHROPIC_API_KEY is not set, uses mock LLM responses.
"""
import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "server"))

HAS_API_KEY = bool(os.getenv("ANTHROPIC_API_KEY"))

# ─── Apply mock BEFORE importing ai modules ──────────────

if not HAS_API_KEY:
    print("(No ANTHROPIC_API_KEY set — using mock LLM responses)\n")

    async def _mock_llm_json(prompt, system="", model="", max_tokens=2048):
        return {
            "todos": [{"title": "重构大疆上传模块接口", "note": "接口设计有问题", "deadline": "明天"}],
            "consumptions": [{"item": "咖啡", "amount": None, "category": "drink"}],
            "commands": [{"action": "restart_dev", "target": "dev-server"}],
            "notes": [{"content": "上传进度回调在弱网下丢包率高"}],
        }

    async def _mock_llm(prompt, system="", model="", max_tokens=2048):
        return """## 今日总结

### 工作
- 重构大疆上传模块接口（进行中）
- Git 提交 3 次

### 消费
- 咖啡 x1

### 状态
- 上午效率不错

### 卡点
- 上传进度回调在弱网下有问题"""

    # Patch BEFORE other modules import from client
    import ai.client as client_mod
    client_mod.call_llm_json = _mock_llm_json
    client_mod.call_llm = _mock_llm


# Now safe to import — they'll use the mock if API key is missing
from ai.voice_parser import parse_voice
from ai.summarizer import generate_daily_summary


async def test_voice_parser():
    transcript = "大疆视频上传模块接口设计有问题，明天重构，喝了第二杯咖啡，帮我重启 dev 服务"

    result = await parse_voice(transcript)

    print(f"  Transcript: {transcript}")
    print(f"  TODOs: {len(result.get('todos', []))}")
    for t in result.get("todos", []):
        print(f"    - {t['title']} (deadline: {t.get('deadline', 'none')})")
    print(f"  Consumptions: {len(result.get('consumptions', []))}")
    for c in result.get("consumptions", []):
        print(f"    - {c['item']} (amount: {c.get('amount', '?')})")
    print(f"  Commands: {len(result.get('commands', []))}")
    for c in result.get("commands", []):
        print(f"    - {c['action']} -> {c['target']}")
    print(f"  Notes: {len(result.get('notes', []))}")
    for n in result.get("notes", []):
        print(f"    - {n['content'][:80]}")

    assert "todos" in result
    assert "consumptions" in result
    assert "commands" in result
    assert "notes" in result
    print("  PASSED")


async def test_summarizer():
    events = [
        {"event_type": "desktop.git.commit", "raw_data": json.dumps({"repo": "/proj/dji", "branch": "main", "message": "fix upload callback"})},
        {"event_type": "desktop.git.commit", "raw_data": json.dumps({"repo": "/proj/dji", "branch": "main", "message": "refactor upload module"})},
        {"event_type": "desktop.shell.command", "raw_data": json.dumps({"cmd": "docker-compose up", "cwd": "/proj"})},
        {"event_type": "desktop.system.unlock", "raw_data": json.dumps({})},
        {"event_type": "mobile.voice", "raw_data": json.dumps({"transcript": "大疆接口要重构，第二杯咖啡"})},
    ]

    summary = await generate_daily_summary(events)

    print(f"  Summary length: {len(summary)} chars")
    print(f"  Preview:")
    for line in summary.split("\n")[:8]:
        print(f"    {line}")

    assert len(summary) > 20, "Summary too short"
    print("  PASSED")


async def main():
    print("=== AI Pipeline Tests ===\n")

    print("[1] Voice Parser (text → structured)")
    await test_voice_parser()
    print()

    print("[2] Daily Summarizer (events → markdown)")
    await test_summarizer()
    print()

    provider = "DeepSeek" if "deepseek" in os.getenv("ANTHROPIC_BASE_URL", "") else "Anthropic/DeepSeek"
    print(f"=== All AI tests passed (mock={not HAS_API_KEY}, provider={provider}) ===")


if __name__ == "__main__":
    asyncio.run(main())
