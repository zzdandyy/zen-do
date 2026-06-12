import json
import logging

from .client import call_llm_json, FAST_MODEL

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """你是一个个人数据助手。你的任务是从用户的语音记录中提取结构化信息。

用户说的话可能包含多种类型的信息，你需要一次性全部提取出来。

返回一个 JSON 对象，格式如下：
{
  "todos": [
    {"title": "任务标题", "note": "备注", "deadline": "今天/明天/本周/null"}
  ],
  "consumptions": [
    {"item": "物品名称", "amount": 金额数字, "category": "food/drink/other"}
  ],
  "commands": [
    {"action": "操作名称", "target": "目标服务"}
  ],
  "notes": [
    {"content": "想法或笔记内容"}
  ]
}

规则：
- 如果某个类别没有内容，返回空数组 []
- 不要编造用户没说过的内容
- 金额使用数字类型，如果没有提及金额则不填
- deadline 如果没有明确说时间，填 null
- 命令只提取用户明确想要执行的操作
- 使用中文回复"""

USER_PROMPT_TEMPLATE = "请分析以下语音记录：\n\n{transcript}"


async def parse_voice(transcript: str) -> dict:
    """Parse a voice transcript into structured data."""
    prompt = USER_PROMPT_TEMPLATE.format(transcript=transcript)
    result = await call_llm_json(prompt, SYSTEM_PROMPT, model=FAST_MODEL, max_tokens=1024)

    logger.info(
        f"Voice parsed: {len(result.get('todos', []))} todos, "
        f"{len(result.get('consumptions', []))} consumptions, "
        f"{len(result.get('commands', []))} commands, "
        f"{len(result.get('notes', []))} notes"
    )
    return result
