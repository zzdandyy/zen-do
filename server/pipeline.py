"""Unified AI generation pipeline.

Daily reads ai.stats.hourly blocks, weekly/monthly read summary text.
Daily uses two separate AI calls: one for pure Markdown summary, one for structured overview+insights.
"""

import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone, timedelta

from ai.client import call_llm, call_llm_json
from ai.hourly import _format_event
from ai.utils import LOCAL_TZ, local_now, utc_range_for_local_date, today_str
from models import Message, MsgType, Sender
from preprocessor import EventPreprocessor

logger = logging.getLogger(__name__)

preprocessor = EventPreprocessor()

# ── Daily: Summary (pure Markdown) ────────────────────────────

DAILY_SUMMARY_PROMPT = """你是 Zendo，用户的私人数据助理。根据全天手机+电脑的预处理数据，写一份日终总结。

小时 AI 负责归纳"这一刻发生了什么"。你的工作是回答"今天是个什么样的一天"——把离散事件串联成有血有肉的故事。

## 输出

纯 Markdown 文本（不要 JSON，不要代码块）。你写的东西会直接展示给用户阅读。

## 写作要求

你不是在做流水账。你是在讲今天的故事。找到主线，分出章节，让读者感受到一天的节奏。

**结构**
- 用 `## 今日时间线` 作为主标题
- 章节标题用 emoji + 平实描述 + 时间范围，如「### 💻 下午编码 (13:30 - 18:36)」「### 🚶 通勤与放松」「### 🌙 睡前」
- 章节内用 `**时间点**` 标记关键转折：「**14:07** 解锁电脑，重新进入编码状态」
- 章节之间用 `---` 分隔
- 结尾用「### ⚡ 特别亮点」收束，提炼 2-3 条今天最值得注意的事

**叙事**
- 像给朋友讲今天发生了什么，不要 LinkedIn 式的鸡血文案
- 把零散事件还原成行为片段，不要逐条罗列时间线
- 好："故事从午间的沉寂开始。你 13:30 编辑完最后一批文件后就锁屏离开了。**14:07** 解锁电脑，重新进入编码状态，随后四个小时里连续提交了 29 次代码。"
- 差："13:30编辑文件后锁屏。14:07解锁电脑。14:10开始编码。15:00提交代码。"

**具体**
- 保留 App 名（微信、B站、美团、豆瓣...）、Git 提交内容、浏览器域名
- 好："完成了从 Android App 重设计到 UI 3.0 全面改版"
- 差："做了一些开发工作"

**分析但不评判**
- 用数据做合理推断："15:00 到 18:36 连续 29 次提交，下午是编码最密集的时段"
- 不用嫌弃语气："这一躺就是将近两小时"
- 不脑补数据缺失之后的事情

**禁止**
- 鸡血/油腻词汇：马拉松、引擎、高光、惊人、壮举、犒劳、火力全开、心流、鏖战、厮杀、征服、碾压"""

# ── Daily: Overview + Insights (structured JSON) ──────────────

DAILY_OVERVIEW_PROMPT = """你是 Zendo，用户的私人数据助理。根据全天手机+电脑的预处理数据，提取关键信息和洞察。

## 输出格式

严格输出 JSON（不要 Markdown 代码块）:

{
  "overview": "2-3句中文概述，总结今天的关键特征和节奏",
  "insights": [
    {
      "type": "health|work|consumption|anomaly|achievement",
      "level": "info|warning|praise",
      "title": "≤20字",
      "detail": "≤50字，含数据",
      "suggestion": "≤30字（可选）"
    }
  ]
}

## 要求

- overview: 2-3 句话，抓住今天的核心特征。干净、不煽情
- insights: 2-5 条，覆盖不同 type
- 用数据说话，做合理分析。例如"夜间睡眠 6.2 小时，低于成人推荐的 7-8 小时"是可以的
- 不要只说好话，数据异常或值得注意的行为要诚实指出
- 禁止空洞的心理学词汇：心流、碎片化、摸鱼、状态、注意力质量"""

# ── Weekly / Monthly (keep unified) ───────────────────────────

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
    "daily": DAILY_OVERVIEW_PROMPT,  # kept for backward compat (weekly/monthly still use unified)
    "weekly": WEEKLY_SYSTEM_PROMPT,
    "monthly": MONTHLY_SYSTEM_PROMPT,
}

# ── Pipeline ─────────────────────────────────────────────────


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
                        event_count, noise_count, patterns
    """
    # ── Daily: read from hourly blocks, split into two AI calls ──
    if period == "daily":
        return await _generate_daily_from_hourly(store, user_id, target_date, summary_cache)

    # ── Weekly / Monthly: read from daily/weekly summary text ──
    events = await _fetch_events(store, user_id, period, target_date)
    if not events:
        logger.info(f"Pipeline: no events for {period} {target_date}")
        return None

    # 2. Preprocess
    processed = preprocessor.process(events, target_date)

    # 3. Build prompt
    system_prompt = PROMPTS.get(period, WEEKLY_SYSTEM_PROMPT)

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
    try:
        result = await call_llm_json(
            user_prompt,
            system=system_prompt,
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


def _build_daily_data_prompt(target_date: str, blocks: list[dict], events: list[dict] | None = None) -> str:
    """Build the shared data prompt from hourly blocks + raw event timeline."""
    prompt_parts = [f"日期: {target_date}"]
    prompt_parts.append(f"小时统计块: {len(blocks)} 个（{blocks[0].get('hour', '?')}:00 — {blocks[-1].get('hour', '?')}:00）")
    prompt_parts.append("")

    # ── Raw event timeline (key events only, before hourly summaries) ──
    if events:
        signal_types = {
            "desktop.git.commit", "desktop.git.merge", "desktop.browser.visit",
            "desktop.app.foreground", "desktop.file.edit", "desktop.clipboard.copy",
            "desktop.system.lock", "desktop.system.unlock",
            "android.notification.posted", "android.usage.foreground",
            "android.device.screen_on", "android.device.screen_off", "android.device.unlock",
            "android.sensor.steps", "android.network.wifi_connected", "android.network.wifi_disconnected",
            "desktop.network.wifi_connected", "desktop.network.wifi_disconnected",
            "mobile.voice", "android.telephony.call",
        }
        lines = []
        for e in events:
            et = e.get("event_type", "")
            if et not in signal_types:
                continue
            line = _format_event(e)
            if line:
                lines.append(line)
        if lines:
            prompt_parts.append("## 原始事件时间线")
            prompt_parts.append("\n".join(lines))
            prompt_parts.append("")

    # Aggregate cumulative stats from the last block
    last_block = blocks[-1]
    raw_stats = last_block.get("raw_stats", {})
    cumulative = last_block.get("cumulative", {})
    final_stats = {**raw_stats, **cumulative}

    # ── Stats table ──
    prompt_parts.append("## 全天累计统计")
    prompt_parts.append(f"- 步数: {cumulative.get('steps', 0)}")
    prompt_parts.append(f"- 编码: {cumulative.get('coding_minutes', 0):.1f}min")
    prompt_parts.append(f"- 屏幕: {cumulative.get('screen_minutes', 0):.1f}min")
    prompt_parts.append(f"- 消费: ¥{cumulative.get('total_spent', 0):.2f}")
    prompt_parts.append(f"- 通知: {cumulative.get('notification_count', 0)}条")
    prompt_parts.append(f"- Git: {cumulative.get('git_commits', 0)}次提交")
    prompt_parts.append(f"- 休息: {cumulative.get('rest_minutes', 0):.0f}min")
    sleep_h = raw_stats.get('sleep_hours', 0)
    nap_h = raw_stats.get('nap_hours', 0)
    if sleep_h or nap_h:
        prompt_parts.append(f"- 睡眠: {sleep_h}h 午休: {nap_h}h")
    top_apps = raw_stats.get('top_apps', [])
    if top_apps:
        apps_str = ", ".join(f"{a['name']} {a['minutes']}min" for a in top_apps[:8])
        prompt_parts.append(f"- 常用应用: {apps_str}")
    notif_by_app = raw_stats.get('notification_by_app', [])
    if notif_by_app:
        notif_str = ", ".join(f"{a['app']}×{a['count']}" for a in notif_by_app[:5])
        prompt_parts.append(f"- 通知来源: {notif_str}")
    browser_domains = raw_stats.get('top_browser_domains', [])
    if browser_domains:
        b_str = ", ".join(f"{b['domain']} {b['minutes']}min" for b in browser_domains[:8])
        prompt_parts.append(f"- 浏览器: {b_str}")
    prompt_parts.append("")

    # ── Patterns ──
    all_patterns = []
    for blk in blocks:
        all_patterns.extend(blk.get("patterns", []))
    if all_patterns:
        prompt_parts.append("## 检测到的行为模式")
        for p in all_patterns:
            prompt_parts.append(f"- {p.get('start', '?')}-{p.get('end', '?')} [{p.get('type', '?')}] {p.get('description', '')}")
        prompt_parts.append("")

    # ── Hourly narratives + attachments ──
    prompt_parts.append("## 每小时叙述")
    for blk in blocks:
        h = blk.get("hour", "?")
        narrative = blk.get("narrative", "")
        if narrative:
            prompt_parts.append(f"  {h:02d}:00 — {narrative}")
        commits = blk.get("git_commits", [])
        for c in commits:
            prompt_parts.append(f"    [git] {c.get('ts', '?')} {c.get('message', '')}")
        visits = blk.get("browser_visits", [])
        if visits:
            domains = list(dict.fromkeys(v['domain'] for v in visits if v.get('domain')))
            titles = [v['title'] for v in visits if v.get('title') and v['title'] not in ('Zendo', '禅堂')]
            if titles:
                prompt_parts.append(f"    [浏览] {', '.join(titles[:5])}")
            elif domains:
                prompt_parts.append(f"    [浏览] {', '.join(domains[:5])}")
        notifs = blk.get("important_notifications", [])
        for n in notifs:
            prompt_parts.append(f"    [通知] {n.get('ts', '?')} {n.get('app', '')}: {n.get('title', '')}")
        consumed = blk.get("consumption_items", [])
        for co in consumed:
            prompt_parts.append(f"    [消费] {co.get('ts', '?')} {co.get('item', '')} ¥{co.get('amount', 0)}")
        prompt_parts.append("")

    return "\n".join(prompt_parts)


async def _generate_daily_from_hourly(
    store, user_id: str, target_date: str, summary_cache=None
) -> dict | None:
    """Generate daily summary from ai.stats.hourly blocks.

    Uses two separate AI calls:
      1. call_llm() → pure Markdown summary (focused on writing quality)
      2. call_llm_json() → structured {overview, insights} (focused on analysis)

    Both calls share the same data prompt and run concurrently.
    """
    start, end = utc_range_for_local_date(target_date)
    rows = await store.query_range_all(user_id, start, end)

    # Collect hourly blocks + raw events for this date
    blocks: list[dict] = []
    raw_events: list[dict] = []
    for row in rows:
        et = row.get("event_type", "")
        if et == "ai.stats.hourly":
            raw = row.get("raw_data", "{}")
            if isinstance(raw, str):
                try:
                    raw = json.loads(raw)
                except Exception:
                    continue
            if raw.get("date") == target_date:
                blocks.append(raw)
        elif et.startswith("desktop.") or et.startswith("android.") or et.startswith("mobile."):
            raw_events.append(row)

    blocks.sort(key=lambda b: b.get("hour", 0))

    if not blocks:
        logger.info(f"Daily: no hourly blocks for {target_date}")
        return None

    # Build shared data prompt (includes raw event timeline)
    data_prompt = _build_daily_data_prompt(target_date, blocks, raw_events)

    # Stats & patterns for final result
    last_block = blocks[-1]
    raw_stats = last_block.get("raw_stats", {})
    cumulative = last_block.get("cumulative", {})
    final_stats = {**raw_stats, **cumulative}
    all_patterns = []
    for blk in blocks:
        all_patterns.extend(blk.get("patterns", []))

    # ── Two concurrent AI calls ──
    summary_text = None
    overview_result = None

    async def fetch_summary():
        nonlocal summary_text
        try:
            summary_text = await call_llm(data_prompt, system=DAILY_SUMMARY_PROMPT)
            # Strip code blocks if the model wraps it
            if summary_text.startswith("```"):
                lines = summary_text.split("\n")
                if lines[-1].strip() == "```":
                    lines = lines[1:-1]
                else:
                    lines = lines[1:]
                summary_text = "\n".join(lines)
        except Exception as e:
            logger.error(f"Daily summary AI call failed for {target_date}: {e}")

    async def fetch_overview():
        nonlocal overview_result
        try:
            overview_result = await call_llm_json(
                "请提取今天的概述和洞察。\n\n" + data_prompt,
                system=DAILY_OVERVIEW_PROMPT,
            )
        except Exception as e:
            logger.error(f"Daily overview AI call failed for {target_date}: {e}")

    await asyncio.gather(fetch_summary(), fetch_overview())

    if not summary_text and not overview_result:
        return None

    # Build unified result
    overview = overview_result.get("overview") if isinstance(overview_result, dict) else None
    insights = overview_result.get("insights", []) if isinstance(overview_result, dict) else []

    unified = {
        "date": target_date,
        "period": "daily",
        "overview": overview or "",
        "insights": insights,
        "summary": summary_text or "",
        "stats": final_stats,
        "event_count": sum(b.get("event_count", 0) for b in blocks),
        "noise_count": sum(b.get("noise_count", 0) for b in blocks),
        "patterns": all_patterns,
    }

    # Store in DB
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
        f"Daily from hourly: {target_date} ({len(blocks)} blocks, "
        f"summary {len(summary_text or '')} chars, {len(insights)} insights)"
    )

    if summary_cache:
        summary_cache.put("daily", target_date, unified)

    return unified
