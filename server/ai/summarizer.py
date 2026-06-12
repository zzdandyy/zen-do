import logging

from .client import call_llm, DEFAULT_MODEL

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """你是一个个人数据分析师。你会收到用户一天中自动采集的行为事件数据，
你的任务是根据这些数据生成一份有用的日终总结。

总结要求：
1. 按维度分组：工作产出、消费饮食、想法笔记、身体状态
2. 标记异常模式——和常规不一样的行为
3. 如果某类数据不足，不要硬编，诚实说明"今天记录较少"
4. 语气简洁、直接，像朋友聊天，不要 AI 味
5. 用 Markdown 格式输出

数据说明：
- desktop.git.commit: 代码提交记录
- desktop.shell.command: 终端命令
- desktop.file.edit: 文件编辑（时间段内编辑的文件列表）
- desktop.system.lock/unlock: 锁屏/解锁（可以推算离开工位时间）
- mobile.voice: 用户说的话（已解析）
- mobile.sensor.*: 手机传感器数据
- ai.parsed: AI 解析的消费、TODO、命令等结构化数据"""


def _format_events_for_prompt(events: list[dict]) -> str:
    """Format a list of event dicts into a compact string for the LLM."""
    lines = []
    for e in events:
        event_type = e.get("event_type", "unknown")
        raw = e.get("raw_data", "{}")
        if isinstance(raw, str):
            import json
            raw = json.loads(raw)

        # Compact per-type formatting
        if event_type == "desktop.git.commit":
            msg = raw.get("message", "")
            repo = raw.get("repo", "").split("/")[-1] if raw.get("repo") else ""
            lines.append(f"[git] {repo}: {msg}")

        elif event_type == "desktop.shell.command":
            cmd = raw.get("cmd", "")
            lines.append(f"[shell] {cmd}")

        elif event_type == "desktop.file.edit":
            count = raw.get("count", len(raw.get("files", [])))
            lines.append(f"[files] {count} files edited")

        elif event_type == "desktop.system.lock":
            lines.append("[system] 锁屏")

        elif event_type == "desktop.system.unlock":
            lines.append("[system] 解锁")

        elif event_type == "mobile.voice":
            transcript = raw.get("transcript", "")[:100]
            lines.append(f"[voice] {transcript}")

        elif event_type == "ai.parsed":
            import json
            raw = e.get("raw_data", "{}")
            if isinstance(raw, str):
                raw = json.loads(raw)
            if raw:
                t = raw.get("result_type", "")
                d = raw.get("data", {})
                if t == "consumption":
                    lines.append(f"[消费] {d.get('item', '')} ¥{d.get('amount', '?')}")
                elif t == "todo":
                    lines.append(f"[TODO] {d.get('title', '')}")
                elif t == "note":
                    lines.append(f"[笔记] {d.get('content', '')[:80]}")
                elif t == "command":
                    lines.append(f"[命令] {d.get('action', '')} -> {d.get('target', '')}")

        else:
            import json
            raw_str = json.dumps(raw, ensure_ascii=False)[:120] if raw else ""
            lines.append(f"[{event_type}] {raw_str}")

    return "\n".join(lines)


async def generate_daily_summary(events: list[dict]) -> str:
    """Generate a daily summary from a list of events."""
    if not events:
        return "今天没有任何记录。"

    events_text = _format_events_for_prompt(events)
    prompt = f"以下是今天的事件数据（{len(events)} 条）：\n\n{events_text}\n\n请生成今天的总结。"

    summary = await call_llm(prompt, SYSTEM_PROMPT, model=DEFAULT_MODEL, max_tokens=2048)
    logger.info(f"Daily summary generated ({len(summary)} chars)")
    return summary
