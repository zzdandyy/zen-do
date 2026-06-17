"""Unified AI generation pipeline — v4.

Daily: Sense Maker LLM → 3-way fan-out (Overview / Insights / Markdown).
Weekly/Monthly: read from daily summary text, single AI call.

Snapshot schedule: 09:00, 12:00, 16:00, 21:00 (incremental, in-memory only),
00:01 (full-day final, persisted as ai.summary.daily).
"""

import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone, timedelta

from ai.client import call_llm, call_llm_json
from ai.sense_maker import run_sense_maker
from ai.utils import LOCAL_TZ, local_now, utc_range_for_local_date, today_str
from models import Message, MsgType, Sender
from stats import compute_stats

logger = logging.getLogger(__name__)

# ── Snapshot time → label and range ──────────────────────────────

SNAPSHOT_TIMES = {
    "09:00": ("00:00", "09:00"),
    "12:00": ("09:00", "12:00"),
    "16:00": ("12:00", "16:00"),
    "21:00": ("16:00", "21:00"),
    "00:01": ("21:00", "24:00"),
}


# ── Fan-out: Overview prompt ─────────────────────────────────────

OVERVIEW_SYSTEM_PROMPT = """你是 Zendo，用户的私人数据助理。根据用户的状态时间线（State Timeline）和关键事件，写 2-3 句中文概述。

要求：
- 第三人称客观陈述，禁止跟用户对话（不要出现"你"）
- 干净简洁，不煽情不做作
- 覆盖一天的主要活动节奏（休息、工作、通勤、娱乐等）
- 提到 1-2 个关键数字但不要堆砌

输出：纯文本，2-3 句话。不要加任何前缀或后缀。"""


# ── Fan-out: Insights prompt ─────────────────────────────────────

INSIGHTS_SYSTEM_PROMPT = """你是 Zendo，用户的私人数据助理。根据用户的状态时间线（State Timeline）、关键事件和机械统计，提取结构化洞察。

严格输出 JSON 数组：
[
  {"type": "health|work|consumption|anomaly|achievement", "level": "info|warning|praise", "title": "≤20字", "detail": "≤50字"}
]

## 硬基准（必须遵守）

- 总休息时间（睡眠+午休）< 6 小时 → level: warning, type: health
- 单次连续编码 > 90 分钟 → level: praise, type: work
- 步数 < 2000 且非休息日 → level: info, type: health
- 发现明显的异常行为模式 → type: anomaly

## 禁止

- 心理学词汇（心流、碎片化、注意力质量、专注力、意志力）
- 道德评判词汇（"躺平""自制力差""应该多运动""又熬夜了"）
- 冗余或重复的洞察（2-5 条即可，宁缺毋滥）

## 洞察类型说明

- health: 睡眠、运动、休息相关
- work: 编码、会议、产出相关
- consumption: 消费、支付相关
- anomaly: 异常行为、数据异常
- achievement: 成就、里程碑"""


# ── Fan-out: Markdown daily report prompt ────────────────────────

MARKDOWN_DAILY_PROMPT = """你是 Zendo，用户的私人数据助理。根据用户全天的状态时间线（State Timeline）、关键事件和机械统计，写一份完整的日终总结（Markdown 格式）。

## 结构

### 今日概览
用 `## 今日概览` 开头，1-2 句话概述全天节奏。

### 指标总览
用一个 Markdown 表格展示今天核心指标：

| 指标 | 数值 |
|------|------|
| 步数 | XXX |
| 编码 | XXX 分钟 |
| 屏幕 | XXX 分钟 |
| 通知 | XXX 条 |
| Git | XXX 次提交 |
| 消费 | ¥XXX |
| 休息 | X.Xh 睡眠 + X.Xh 午休 |

### 阶段状态重构
用 `## 阶段状态` 开头。按时间顺序，每个状态段写一小节：

「### emoji + 状态标签 + 时间范围」

小节内：2-4 句话描述这段时间的行为和关键事件。把零散事件还原成行为片段。

emoji 映射参考：
- 深度睡眠 → 😴
- 浅睡/午休 → 💤
- 晨间浏览 → 🌅
- 通勤 → 🚇
- 专注编码 → 💻
- 碎片切换 → 🔀
- 休闲娱乐 → 🎮
- 用餐 → 🍽️
- 晚间休息 → 🌙
- 会议/协作 → 🤝
- 运动/步行 → 🏃
- 其他 → 📌

### 特别亮点
用 `## ⚡ 特别亮点` 收束，1-2 条值得关注的数据或行为。

## 写作原则

- 把零散事件还原成行为片段，不要逐条罗列
- 用具体名称（App 名、Git 提交信息），不说"做了一些开发工作"
- 不脑补。你看到的是行为和数字，不是用户的动机
- 叙事不报数字（数值汇总表里已经展示过了）
- 禁止油腻词汇（马拉松、心流、鏖战、高光等）
- 禁止道德评判

输出：纯 Markdown 文本（不要 JSON，不要代码块）。"""


# ── Weekly / Monthly (keep unified) ──────────────────────────────

WEEKLY_SYSTEM_PROMPT = """你是 Zendo，个人数据分析师。用户是程序员。

根据一周每天的 AI 日终总结，生成周报。

输出 JSON:
{
  "overview": "本周 2-3 句概述",
  "insights": [...],
  "summary": "完整 Markdown 周报，包含每日概览、趋势分析、工作产出、生活习惯、下周建议"
}

## 周报要求
- 按天回顾（每天1-2句，基于日终总结）
- 本周关键指标总量：编码时间、步数、消费、睡眠
- 发现趋势和异常
- 提出下周改进建议（1-2条即可，不要唠叨）"""

MONTHLY_SYSTEM_PROMPT = """你是 Zendo，个人数据分析师。用户是程序员。

根据一个月各周的 AI 周报，生成月报。

输出 JSON:
{
  "overview": "本月 2-3 句概述",
  "insights": [...],
  "summary": "完整 Markdown 月报，包含各周概览、月度趋势、工作主题、生活维度、下月建议"
}

## 月报要求
- 按周回顾（每周1-2句，基于周报）
- 月度关键指标趋势
- 识别月度工作主题和产出
- 运动、消费、睡眠等生活维度
- 下月展望"""

PROMPTS = {
    "daily": MARKDOWN_DAILY_PROMPT,
    "weekly": WEEKLY_SYSTEM_PROMPT,
    "monthly": MONTHLY_SYSTEM_PROMPT,
}


# ── Pipeline entry points ────────────────────────────────────────

async def generate_summary(
    store, user_id: str, period: str, target_date: str, summary_cache=None
) -> dict | None:
    """Generate a summary for the given period.

    Args:
        store: EventStore instance
        user_id: user identifier
        period: "daily" | "weekly" | "monthly"
        target_date: date string (YYYY-MM-DD) for daily, or period label
        summary_cache: optional SummaryCache to update after generation

    Returns:
        dict with keys: date, period, overview, insights, summary, stats,
                        state_timeline, key_events
    """
    if period == "daily":
        return await _generate_daily_v4(store, user_id, target_date, summary_cache, is_final=True)

    # ── Weekly / Monthly: read from daily/weekly summary events ──
    return await _generate_weekly_monthly(store, user_id, period, target_date, summary_cache)


async def run_snapshot(
    store,
    user_id: str,
    date_str: str,
    snapshot_label: str,
    snapshot_cache,
    summary_cache=None,
) -> dict | None:
    """Run a single snapshot (called by scheduler).

    Snapshot labels: "09:00", "12:00", "16:00", "21:00", "00:01"
    Only "00:01" is the daily_final that persists to DB.
    Others are incremental and stored only in snapshot_cache.
    """
    time_range = SNAPSHOT_TIMES.get(snapshot_label)
    if not time_range:
        logger.error(f"Unknown snapshot label: {snapshot_label}")
        return None

    start_local, end_local = time_range

    # Fetch all events for today so far
    day_start, day_end = utc_range_for_local_date(date_str)
    rows = await store.query_range_all(user_id, day_start, day_end)

    # Filter out AI-generated events
    raw_events = []
    for row in rows:
        et = row.get("event_type", "")
        if et.startswith("ai.summary.") or et == "ai.stats.hourly":
            continue
        raw_events.append(row)

    # Filter events within the snapshot time range
    zone = timezone(timedelta(hours=8))
    range_start = datetime.fromisoformat(f"{date_str}T{start_local}:00").replace(tzinfo=zone)
    range_end = datetime.fromisoformat(f"{date_str}T{end_local}:00").replace(tzinfo=zone)

    range_start_utc = range_start.astimezone(timezone.utc)
    range_end_utc = range_end.astimezone(timezone.utc)

    range_events = []
    for e in raw_events:
        ts_str = e.get("timestamp", "")
        try:
            ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
            if range_start_utc <= ts < range_end_utc:
                range_events.append(e)
        except (ValueError, TypeError):
            continue

    is_final = snapshot_label == "00:01"

    # Get previous timeline from cache for incremental mode
    previous_timeline = None
    if not is_final and snapshot_cache:
        cached = snapshot_cache.get(user_id, date_str)
        if cached:
            previous_timeline = cached.get("state_timeline")

    return await _generate_daily_v4(
        store, user_id, date_str, summary_cache,
        is_final=is_final,
        snapshot_cache=snapshot_cache,
        range_events=range_events,
        full_events=raw_events,
        start_local=start_local,
        end_local=end_local,
        previous_timeline=previous_timeline,
    )


# ── Internal: Daily v4 ───────────────────────────────────────────

async def _generate_daily_v4(
    store,
    user_id: str,
    target_date: str,
    summary_cache=None,
    is_final: bool = True,
    snapshot_cache=None,
    range_events: list[dict] | None = None,
    full_events: list[dict] | None = None,
    start_local: str = "00:00",
    end_local: str = "24:00",
    previous_timeline: list[dict] | None = None,
) -> dict | None:
    """Generate daily summary using Sense Maker + Fan-out.

    1. Fetch (or use provided) raw events
    2. Compute mechanical stats
    3. Run Sense Maker → State Timeline + Key Events
    4. Fan-out 3 parallel LLM calls: Overview, Insights, Markdown
    5. If is_final: store as ai.summary.daily, update caches
       If snapshot: update snapshot_cache only
    """
    # 1. Fetch events if not provided
    if range_events is None:
        day_start, day_end = utc_range_for_local_date(target_date)
        rows = await store.query_range_all(user_id, day_start, day_end)
        range_events = []
        for row in rows:
            et = row.get("event_type", "")
            if et.startswith("ai.summary.") or et == "ai.stats.hourly":
                continue
            range_events.append(row)

    if not range_events:
        logger.info(f"Daily v4: no events for {target_date}")
        return None

    events_for_stats = full_events if full_events else range_events

    # 2. Compute mechanical stats
    mech_stats = compute_stats(events_for_stats)

    # 3. Sense Maker
    sense_result = await run_sense_maker(
        events=range_events,
        start_local=start_local,
        end_local=end_local,
        mechanical_stats=mech_stats,
        previous_timeline=previous_timeline,
    )

    state_timeline = sense_result["state_timeline"]
    key_events = sense_result["key_events"]

    # 4. Build fan-out data prompt
    fanout_data = _build_fanout_data_prompt(
        target_date=target_date,
        state_timeline=state_timeline,
        key_events=key_events,
        mech_stats=mech_stats,
    )

    # 5. Fan-out: 3 parallel LLM calls
    overview_text = None
    insights_list = None
    markdown_text = None

    async def fetch_overview():
        nonlocal overview_text
        try:
            overview_text = await call_llm(
                fanout_data,
                system=OVERVIEW_SYSTEM_PROMPT,
            )
            overview_text = overview_text.strip()
        except Exception as e:
            logger.error(f"Overview LLM call failed for {target_date}: {e}")

    async def fetch_insights():
        nonlocal insights_list
        try:
            result = await call_llm_json(
                "请提取今天的洞察。\n\n" + fanout_data,
                system=INSIGHTS_SYSTEM_PROMPT,
            )
            if isinstance(result, list):
                insights_list = result
            elif isinstance(result, dict):
                insights_list = result.get("insights", [])
            else:
                insights_list = []
        except Exception as e:
            logger.error(f"Insights LLM call failed for {target_date}: {e}")
            insights_list = []

    async def fetch_markdown():
        nonlocal markdown_text
        try:
            markdown_text = await call_llm(
                fanout_data,
                system=MARKDOWN_DAILY_PROMPT,
            )
            if markdown_text:
                # Strip code blocks if the model wraps it
                text = markdown_text.strip()
                if text.startswith("```"):
                    lines = text.split("\n")
                    if lines[-1].strip() == "```":
                        lines = lines[1:-1]
                    else:
                        lines = lines[1:]
                    text = "\n".join(lines)
                markdown_text = text
        except Exception as e:
            logger.error(f"Markdown LLM call failed for {target_date}: {e}")

    await asyncio.gather(fetch_overview(), fetch_insights(), fetch_markdown())

    if not overview_text and not markdown_text:
        return None

    # 6. Extract sleep from state_timeline labels
    sleep_hours = 0.0
    nap_hours = 0.0
    for seg in state_timeline:
        label = seg.get("state_label", "")
        time_range_str = seg.get("time_range", "")
        try:
            start_str, end_str = time_range_str.split("-")
            start_h, start_m = map(int, start_str.split(":"))
            end_h, end_m = map(int, end_str.split(":"))
            duration_min = (end_h * 60 + end_m) - (start_h * 60 + start_m)
            if duration_min < 0:
                duration_min += 24 * 60
            hours = duration_min / 60.0
            if "睡眠" in label:
                sleep_hours += hours
            elif "午休" in label or "小憩" in label or "nap" in label.lower():
                nap_hours += hours
        except (ValueError, AttributeError):
            continue

    mech_stats["sleep_hours"] = round(sleep_hours, 1)
    mech_stats["nap_hours"] = round(nap_hours, 1)

    # 7. Build unified result
    unified = {
        "date": target_date,
        "period": "daily",
        "overview": overview_text or "",
        "insights": insights_list or [],
        "summary": markdown_text or "",
        "stats": mech_stats,
        "state_timeline": state_timeline,
        "key_events": key_events,
        "event_count": len(events_for_stats),
    }

    # 8. Store / cache
    if is_final:
        # Persist as ai.summary.daily
        msg = Message(
            msg_id=str(uuid.uuid4()),
            msg_type=MsgType.EVENT,
            sender=Sender.SERVER,
            timestamp=datetime.now(timezone.utc).isoformat(),
            payload={
                "event_id": str(uuid.uuid4()),
                "event_type": "ai.summary.daily",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "raw": unified,
            },
        )
        await store.insert(user_id, msg)
        logger.info(
            f"Daily v4: stored ai.summary.daily for {target_date} "
            f"({len(state_timeline)} states, {len(key_events)} key events, "
            f"summary {len(markdown_text or '')} chars)"
        )

        if summary_cache:
            summary_cache.put("daily", target_date, unified)
    else:
        # Interim snapshot: cache only
        if snapshot_cache:
            snapshot_cache.put(user_id, target_date, {
                "state_timeline": state_timeline,
                "key_events": key_events,
            })
        logger.info(
            f"Snapshot {start_local}-{end_local} for {target_date}: "
            f"{len(state_timeline)} states, {len(key_events)} key events"
        )

    return unified


# ── Internal: Weekly / Monthly ───────────────────────────────────

async def _generate_weekly_monthly(
    store, user_id: str, period: str, target_date: str, summary_cache=None
) -> dict | None:
    """Generate weekly or monthly summary from daily/weekly summary text.

    Reads existing ai.summary.{daily|weekly} events, concatenates their
    overview + summary text, and feeds to a single LLM call.
    """
    # Determine source period and date range
    if period == "weekly":
        source_type = "ai.summary.daily"
        # Monday to Sunday
        from datetime import date as date_type
        d = date_type.fromisoformat(target_date)
        monday = d - timedelta(days=d.weekday())
        sunday = monday + timedelta(days=6)
        start, _ = utc_range_for_local_date(monday.isoformat())
        _, end = utc_range_for_local_date(sunday.isoformat())
        source_label = "每日"
    elif period == "monthly":
        source_type = "ai.summary.weekly"
        month_start = f"{target_date[:4]}-{target_date[5:7]}-01"
        start, _ = utc_range_for_local_date(month_start)
        end = None  # open-ended
        source_label = "每周"
    else:
        return None

    # Fetch source summary events
    rows = await store.query_range_all(user_id, start, end)
    summaries: list[dict] = []
    for row in rows:
        et = row.get("event_type", "")
        if et != source_type:
            continue
        raw = row.get("raw_data", "{}")
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except Exception:
                continue
        summaries.append(raw)

    if not summaries:
        logger.info(f"{period}: no {source_type} events for {target_date}")
        return None

    # Build prompt from summary texts
    prompt_parts = [f"以下是{target_date}期间各{source_label}的数据摘要：\n"]
    for s in summaries:
        date = s.get("date", "?")
        overview = s.get("overview", "")
        summary = s.get("summary", "")
        prompt_parts.append(f"## {date}")
        if overview:
            prompt_parts.append(f"概述: {overview}")
        if summary:
            # Truncate very long summaries
            prompt_parts.append(summary[:2000])
        prompt_parts.append("")

    system_prompt = PROMPTS.get(period, WEEKLY_SYSTEM_PROMPT)
    user_prompt = "\n".join(prompt_parts)
    user_prompt += f"\n请生成{target_date}的{'周报' if period == 'weekly' else '月报'}。"

    try:
        result = await call_llm_json(user_prompt, system=system_prompt)
    except Exception as e:
        logger.error(f"{period} AI call failed for {target_date}: {e}")
        return None

    unified = {
        "date": target_date,
        "period": period,
        "overview": result.get("overview", "") if isinstance(result, dict) else "",
        "insights": result.get("insights", []) if isinstance(result, dict) else [],
        "summary": result.get("summary", "") if isinstance(result, dict) else "",
        "stats": {},
        "state_timeline": [],
        "key_events": [],
        "event_count": len(summaries),
    }

    # Store in DB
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
        f"({len(summaries)} sources, summary {len(unified['summary'])} chars)"
    )

    if summary_cache:
        summary_cache.put(period, target_date, unified)

    return unified


# ── Helpers ──────────────────────────────────────────────────────

def _build_fanout_data_prompt(
    target_date: str,
    state_timeline: list[dict],
    key_events: list[dict],
    mech_stats: dict,
) -> str:
    """Build the shared data prompt for fan-out LLM calls."""
    parts = []
    parts.append(f"日期: {target_date}")
    parts.append("")

    # Mechanical stats
    parts.append("## 机械统计")
    parts.append(f"- 步数: {mech_stats.get('steps', 0)}")
    parts.append(f"- 编码: {mech_stats.get('coding_minutes', 0):.0f} 分钟")
    parts.append(f"- 屏幕: {mech_stats.get('screen_minutes', 0):.0f} 分钟")
    parts.append(f"- 通知: {mech_stats.get('notification_count', 0)} 条")
    parts.append(f"- Git: {mech_stats.get('git_commits', 0)} 次提交")
    spent = mech_stats.get("total_spent", 0)
    if spent > 0:
        parts.append(f"- 消费: ¥{spent:.2f}")

    top_apps = mech_stats.get("top_apps", [])
    if top_apps:
        apps_str = ", ".join(f"{a['name']} {a['minutes']}min" for a in top_apps[:8])
        parts.append(f"- 常用应用: {apps_str}")

    notification_by_app = mech_stats.get("notification_by_app", [])
    if notification_by_app:
        notif_str = ", ".join(f"{a['app']}×{a['count']}" for a in notification_by_app[:5])
        parts.append(f"- 通知来源: {notif_str}")

    browser_domains = mech_stats.get("top_browser_domains", [])
    if browser_domains:
        b_str = ", ".join(f"{b['domain']} {b['minutes']}min" for b in browser_domains[:5])
        parts.append(f"- 浏览器: {b_str}")
    parts.append("")

    # State Timeline
    parts.append("## 状态时间线")
    for seg in state_timeline:
        label = seg.get("state_label", "未知")
        time_range = seg.get("time_range", "")
        confidence = seg.get("confidence", "")
        conf_str = f" [{confidence}]" if confidence else ""
        parts.append(f"- {time_range} | {label}{conf_str}")
        evidence = seg.get("evidence", [])
        for ev in evidence:
            parts.append(f"  · {ev}")
    parts.append("")

    # Key Events
    if key_events:
        parts.append("## 关键事件")
        for ke in key_events:
            parts.append(f"- {ke.get('ts', '?')}: {ke.get('event', '')}")
        parts.append("")

    return "\n".join(parts)
