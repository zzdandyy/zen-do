"""Unified AI generation pipeline.

Replaces the scattered job functions (_daily_summary_job, _weekly_summary_job,
_monthly_summary_job, _interval_summary_job, _update_today_overview) and the
separate Overview/Insights/Summary AI calls with a single orchestrated pipeline:
  1. Fetch events (one DB query)
  2. Preprocess (noise filter, pattern detection, prompt context)
  3. Single AI call (JSON output: overview + insights + summary)
  4. Store result in DB + update cache
"""

import json
import logging
import uuid
from datetime import datetime, timezone, timedelta

from ai.client import call_llm_json, DEFAULT_MODEL
from ai.utils import LOCAL_TZ, local_now, utc_range_for_local_date, today_str
from models import Message, MsgType, Sender
from preprocessor import EventPreprocessor

logger = logging.getLogger(__name__)

preprocessor = EventPreprocessor()

# ── Unified System Prompt ───────────────────────────────────

UNIFIED_SYSTEM_PROMPT = """你是一个个人数据分析师，叫 Zendo。用户是需要通勤上班的程序员。

你的任务是根据用户全天手机+电脑自动采集的事件数据，生成一份完整的日终报告。

## 输出格式

请严格输出以下 JSON（不要 Markdown 代码块）:

{
  "overview": "2-3句温暖中文概述，总结今天 vs 昨天的关键变化",
  "insights": [
    {
      "type": "health|work|consumption|anomaly|achievement",
      "level": "info|warning|praise",
      "title": "不超过20字的标题",
      "detail": "不超过50字的具体描述，包含数据",
      "suggestion": "不超过30字的建议（可选）"
    }
  ],
  "summary": "完整的 Markdown 日终总结，包含时间线叙述、关键发现、数据亮点"
}

## 用户画像
- 程序员，需要通勤上班
- 主要使用 VS Code / Terminal 写代码
- 手机日常：微信、B站、抖音、浏览器
- 可能随时午睡、外出、下班

## 输入说明

你会收到以下结构化数据（而非原始事件流）:

1. **统计摘要**: 关键数字指标
2. **检测到的行为模式**: 由系统预检测的事件组合模式（高置信度请直接采用，中置信度请结合其他证据判断）
3. **逐小时时间线**: 每小时的事件摘要
4. **重要事件**: Git提交、语音记录等

## 时区 & 时段判断
- 所有时间是北京时间（UTC+8）
- 6-9点：起床、通勤 / 9-12点：上午工作 / 12-14点：午休 / 14-18点：下午工作
- 18-21点：下班、通勤、晚餐 / 21-0点：晚间 / 0-6点：睡眠

## 关联规则
- 步数↑ + WiFi切换 = 通勤/外出
- git提交 + 文件编辑 + 浏览器查资料 = 写代码
- 锁屏 + 无步数 + 持续30分钟以上 = 休息/睡觉
- 通知密集 + 应用频繁切换 = 碎片化/摸鱼
- 勿扰模式 = 专注或睡觉

## 总结要求
- 使用温暖、亲切的中文语气
- 按时间顺序叙述
- 关联手机+电脑事件，讲述完整故事而非罗列
- 发现异常或值得关注的模式请指出
- summary 部分使用 Markdown 格式，分段清晰
- insights 部分 2-5 条，每种 type 最多2条
- overview 部分严格 2-3 句话"""

INTERVAL_SYSTEM_PROMPT = """你是 Zendo，个人数据助手。用户是程序员。

根据最近1-2小时的手机+电脑事件数据，生成一个简短的活动快照。

输出 JSON:
{
  "overview": null,
  "insights": [],
  "summary": "1-2个自然段，不超过150字，总结这段时间主要做了什么"
}

## 时段判断
- 6-9点：起床、通勤
- 9-12点：上午工作
- 12-14点：午休
- 14-18点：下午工作
- 18-21点：下班、通勤、晚餐
- 21-0点：晚间
- 0-6点：睡眠

## 要求
- 简短精炼，只抓重点
- 发现事件之间的关联
- 自然段落，不要 Markdown"""

WEEKLY_SYSTEM_PROMPT = """你是 Zendo，个人数据分析师。用户是程序员。

根据一周每天的结构化数据摘要，生成周报。

输出 JSON:
{
  "overview": "本周 2-3 句概述",
  "insights": [...],
  "summary": "完整 Markdown 周报，包含每日概览、趋势分析、工作产出、生活习惯、下周建议"
}

## 周报要求
- 按天回顾（每天1-2句）
- 本周关键指标总量：编码时间、步数、消费、睡眠
- 与上周对比
- 发现趋势和异常
- 提出下周改进建议"""

MONTHLY_SYSTEM_PROMPT = """你是 Zendo，个人数据分析师。用户是程序员。

根据一个月各周的结构化数据摘要，生成月报。

输出 JSON:
{
  "overview": "本月 2-3 句概述",
  "insights": [...],
  "summary": "完整 Markdown 月报，包含各周概览、月度趋势、工作主题、生活维度、下月建议"
}

## 月报要求
- 按周回顾（每周1-2句）
- 月度关键指标趋势
- 识别月度工作主题和产出
- 运动、消费、睡眠等生活维度
- 下月展望"""

PROMPTS = {
    "daily": UNIFIED_SYSTEM_PROMPT,
    "weekly": WEEKLY_SYSTEM_PROMPT,
    "monthly": MONTHLY_SYSTEM_PROMPT,
    "interval": INTERVAL_SYSTEM_PROMPT,
}

# ── Pipeline ─────────────────────────────────────────────────


async def generate_summary(
    store, user_id: str, period: str, target_date: str, summary_cache=None
) -> dict | None:
    """Generate a summary for the given period.

    Args:
        store: EventStore instance
        user_id: user identifier
        period: "daily" | "weekly" | "monthly" | "interval"
        target_date: date string (YYYY-MM-DD) for daily/interval, or period label
        summary_cache: optional SummaryCache to update after generation

    Returns:
        dict with keys: date, period, overview, insights, summary, stats,
                        event_count, noise_count, patterns
    """
    # 1. Fetch events
    events = await _fetch_events(store, user_id, period, target_date)

    # ── Daily: read from hourly blocks ──
    if period == "daily":
        return await _generate_daily_from_hourly(store, user_id, target_date, summary_cache)

    # ── Weekly / Monthly: read from daily/weekly summary text ──
    if not events:
        logger.info(f"Pipeline: no events for {period} {target_date}")
        return None

    # 2. Preprocess
    processed = preprocessor.process(events, target_date)

    # 3. Build prompt
    system_prompt = PROMPTS.get(period, UNIFIED_SYSTEM_PROMPT)

    if period == "weekly":
        user_prompt = (
            f"以下是本周 ({target_date}) 每天的数据摘要:\n\n"
            f"{processed.prompt_context}\n\n"
            f"请生成本周周报。"
        )
    elif period == "monthly":
        user_prompt = (
            f"以下是本月 ({target_date}) 各周的数据摘要:\n\n"
            f"{processed.prompt_context}\n\n"
            f"请生成本月月报。"
        )
    else:
        user_prompt = (
            f"以下是今天 ({target_date}) 的完整数据。\n\n"
            f"{processed.prompt_context}\n\n"
            f"请生成今天的日终总结。"
        )

    # 4. Single AI call
    max_tokens = 512 if period == "interval" else 3072
    try:
        result = await call_llm_json(
            user_prompt,
            system=system_prompt,
            model=DEFAULT_MODEL,
            max_tokens=max_tokens,
        )
    except Exception as e:
        logger.error(f"Pipeline AI call failed for {period} {target_date}: {e}")
        return None

    # 5. Build unified result
    unified = {
        "date": target_date,
        "period": period,
        "overview": result.get("overview") if isinstance(result, dict) else None,
        "insights": result.get("insights", []) if isinstance(result, dict) else [],
        "summary": result.get("summary", "") if isinstance(result, dict) else "",
        "stats": processed.stats,
        "event_count": processed.total_events - processed.noise_events,
        "noise_count": processed.noise_events,
        "patterns": [
            {
                "type": p.type,
                "start_time": p.start_time,
                "end_time": p.end_time,
                "duration_minutes": p.duration_minutes,
                "confidence": p.confidence,
                "description": p.description,
            }
            for p in processed.patterns
        ],
    }

    # 6. Store in DB as ai.summary.{period} event
    event_type = f"ai.summary.{period}"
    msg = Message(
        msg_id=str(uuid.uuid4()),
        msg_type=MsgType.EVENT,
        sender=Sender.SERVER,
        timestamp=datetime.now(timezone.utc).isoformat(),
        payload={
            "event_id": str(uuid.uuid4()),
            "event_type": event_type,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "raw": unified,
        },
    )
    await store.insert(user_id, msg)
    logger.info(
        f"Pipeline: generated {event_type} for {target_date} "
        f"({unified['event_count']} events, {len(unified['summary'])} chars)"
    )

    # 7. Update cache if provided
    if summary_cache:
        summary_cache.put(period, target_date, unified)

    return unified


async def _fetch_events(store, user_id: str, period: str, target_date: str) -> list[dict]:
    """Fetch events for the given period using range queries."""
    if period == "daily":
        start, end = utc_range_for_local_date(target_date)
        return await store.query_range_all(user_id, start, end)

    elif period == "interval":
        # Last 2 hours
        now_utc = datetime.now(timezone.utc)
        start = (now_utc - timedelta(hours=2)).isoformat()
        return await store.query_range_all(user_id, start, now_utc.isoformat())

    elif period == "weekly":
        # Monday to Sunday
        from datetime import date as date_type
        d = date_type.fromisoformat(target_date)
        monday = d - timedelta(days=d.weekday())
        sunday = monday + timedelta(days=6)
        start, _ = utc_range_for_local_date(monday.isoformat())
        _, end = utc_range_for_local_date(sunday.isoformat())
        return await store.query_range_all(user_id, start, end)

    elif period == "monthly":
        # Full month
        month_start = f"{target_date[:4]}-{target_date[5:7]}-01"
        start, _ = utc_range_for_local_date(month_start)
        return await store.query_range_all(user_id, start)  # open-ended

    return []


async def _generate_daily_from_hourly(
    store, user_id: str, target_date: str, summary_cache=None
) -> dict | None:
    """Generate daily summary from ai.stats.hourly blocks (not raw events)."""
    import json as _json

    start, end = utc_range_for_local_date(target_date)
    rows = await store.query_range_all(user_id, start, end)

    # Collect hourly blocks for this date
    blocks: list[dict] = []
    for row in rows:
        if row.get("event_type") != "ai.stats.hourly":
            continue
        raw = row.get("raw_data", "{}")
        if isinstance(raw, str):
            try:
                raw = _json.loads(raw)
            except Exception:
                continue
        if raw.get("date") == target_date:
            blocks.append(raw)

    blocks.sort(key=lambda b: b.get("hour", 0))

    if not blocks:
        logger.info(f"Daily: no hourly blocks for {target_date}")
        return None

    # Build prompt from hourly blocks
    prompt_parts = [f"日期: {target_date}"]
    prompt_parts.append(f"小时统计块: {len(blocks)} 个")
    prompt_parts.append("")

    # Aggregate cumulative stats from the last block
    last_block = blocks[-1]
    final_stats = last_block.get("raw_stats", {})
    cumulative = last_block.get("cumulative", {})

    prompt_parts.append("## 全天累计统计")
    if cumulative:
        for k, v in cumulative.items():
            prompt_parts.append(f"- {k}: {v}")
    prompt_parts.append("")

    # Patterns from all blocks
    all_patterns = []
    for blk in blocks:
        all_patterns.extend(blk.get("patterns", []))
    if all_patterns:
        prompt_parts.append("## 检测到的行为模式")
        for p in all_patterns:
            prompt_parts.append(f"- {p.get('start', '?')}-{p.get('end', '?')} [{p.get('type', '?')}] {p.get('description', '')}")
        prompt_parts.append("")

    # Hourly narratives
    prompt_parts.append("## 每小时叙述")
    for blk in blocks:
        h = blk.get("hour", "?")
        narrative = blk.get("narrative", "")
        if narrative:
            prompt_parts.append(f"  {h:02d}:00 — {narrative}")
        # Add key events
        commits = blk.get("git_commits", [])
        for c in commits:
            prompt_parts.append(f"    [git] {c.get('ts', '?')} {c.get('message', '')}")
        notifs = blk.get("important_notifications", [])
        for n in notifs:
            prompt_parts.append(f"    [通知] {n.get('ts', '?')} {n.get('app', '')}: {n.get('title', '')}")
        consumed = blk.get("consumption_items", [])
        for co in consumed:
            prompt_parts.append(f"    [消费] {co.get('ts', '?')} {co.get('item', '')} ¥{co.get('amount', 0)}")

    prompt_parts.append("")
    prompt_parts.append("请生成今天的日终总结 JSON。")

    user_prompt = "\n".join(prompt_parts)

    try:
        result = await call_llm_json(
            user_prompt,
            system=UNIFIED_SYSTEM_PROMPT,
            model=DEFAULT_MODEL,
            max_tokens=3072,
        )
    except Exception as e:
        logger.error(f"Daily from hourly AI call failed for {target_date}: {e}")
        return None

    # Build unified result
    unified = {
        "date": target_date,
        "period": "daily",
        "overview": result.get("overview") if isinstance(result, dict) else None,
        "insights": result.get("insights", []) if isinstance(result, dict) else [],
        "summary": result.get("summary", "") if isinstance(result, dict) else "",
        "stats": final_stats,
        "event_count": sum(b.get("event_count", 0) for b in blocks),
        "noise_count": sum(b.get("noise_count", 0) for b in blocks),
        "patterns": all_patterns,
    }

    # Store in DB
    import uuid as _uuid
    msg = Message(
        msg_id=str(_uuid.uuid4()),
        msg_type=MsgType.EVENT,
        sender=Sender.SERVER,
        timestamp=datetime.now(timezone.utc).isoformat(),
        payload={
            "event_id": str(_uuid.uuid4()),
            "event_type": "ai.summary.daily",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "raw": unified,
        },
    )
    await store.insert(user_id, msg)
    logger.info(f"Daily from hourly: {target_date} ({len(blocks)} blocks, {len(unified['summary'])} chars)")

    if summary_cache:
        summary_cache.put("daily", target_date, unified)

    return unified
