"""Generate AI-powered insights and reminders from stats."""

import json
import logging

from .client import call_llm_json, FAST_MODEL

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """你是一个个人数据洞察助手。根据用户今天的统计指标和与昨天的对比，生成有价值的观察和提醒。

不要泛泛而谈——每条洞察必须有具体数字支撑。语气温暖但直接，像朋友在关心你。

返回 JSON 数组，每项包含：
{
  "type": "health" | "work" | "consumption" | "anomaly" | "achievement",
  "level": "info" | "warning" | "praise",
  "title": "简短标题（≤20字）",
  "detail": "一句话解释，必须有具体数字（≤50字）",
  "suggestion": "建议操作（可选，≤30字）"
}

生成规则：
- 类型要混合：健康、工作、消费各 1-2 条
- 对比数据很重要：比昨天多/少，比平均值高/低
- 如果某类数据缺失（如没有消费记录），不要编造
- 优先关注异常和值得注意的趋势
- 如果今天数据很少，返回 1-2 条即可，不要硬凑
- 总计返回 2-5 条"""

USER_PROMPT = """今天的统计（{today_label}）：
{stats_text}

昨天的统计：
{yesterday_text}

请生成洞察和提醒。"""


def _format_stats(stats: dict, label: str = "") -> str:
    """Format a stats dict into a readable summary."""
    lines = [label] if label else []
    lines.append(f"- 步数: {stats.get('steps', 0)} 步")
    lines.append(f"- 编码时长: {stats.get('coding_minutes', 0):.0f} 分钟")
    lines.append(f"- Git提交: {stats.get('git_commits', 0)} 次")
    lines.append(f"- 电脑使用: {stats.get('desktop_minutes', 0):.0f} 分钟")
    lines.append(f"- 屏幕时间: {stats.get('screen_minutes', 0):.0f} 分钟")
    lines.append(f"- 消费总额: ¥{stats.get('total_spent', 0):.2f}")
    lines.append(f"- 通知数量: {stats.get('notification_count', 0)} 条")
    lines.append(f"- 睡眠时长: {stats.get('sleep_hours', 0)} 小时")
    lines.append(f"- 午休时长: {stats.get('nap_hours', 0)} 小时")
    lines.append(f"- 通勤时长: {stats.get('commute_minutes', 0)} 分钟")
    lines.append(f"- 电量范围: {stats.get('battery_low', '?')}% → {stats.get('battery_high', '?')}%")
    if stats.get('avg_battery_temp'):
        lines.append(f"- 平均电池温度: {stats['avg_battery_temp']}°C")

    top_apps = stats.get('top_apps', [])
    if top_apps:
        apps_str = ", ".join(f"{a['name']}({a['minutes']}min)" for a in top_apps[:3])
        lines.append(f"- 常用App: {apps_str}")

    top_sites = stats.get('top_browser_domains', [])
    if top_sites:
        sites_str = ", ".join(f"{s['domain']}({s['minutes']}min)" for s in top_sites[:3])
        lines.append(f"- 浏览网站: {sites_str}")

    activity = stats.get('activity_types', [])
    if activity:
        act_str = ", ".join(f"{a['type']}({a['count']}次)" for a in activity[:3])
        lines.append(f"- 活动类型: {act_str}")

    consumption = stats.get('consumption_items', [])
    if consumption:
        items = ", ".join(
            f"{c['item']} ¥{c['amount']}" if c.get('amount') else c['item']
            for c in consumption[:5]
        )
        lines.append(f"- 消费明细: {items}")

    return "\n".join(lines)


async def generate_insights(today_stats: dict, yesterday_stats: dict | None = None) -> list[dict]:
    """Generate AI-powered insights from today's stats (with optional yesterday comparison)."""
    stats_text = _format_stats(today_stats, "今天")
    yesterday_text = _format_stats(yesterday_stats, "昨天") if yesterday_stats else "无昨日数据"
    today_label = today_stats.get("date", "今天")

    prompt = USER_PROMPT.format(
        today_label=today_label,
        stats_text=stats_text,
        yesterday_text=yesterday_text,
    )

    try:
        result = await call_llm_json(prompt, SYSTEM_PROMPT, model=FAST_MODEL, max_tokens=1024)
        if isinstance(result, list):
            logger.info(f"Generated {len(result)} insights")
            return result
        elif isinstance(result, dict) and "insights" in result:
            logger.info(f"Generated {len(result['insights'])} insights")
            return result["insights"]
        return []
    except Exception as e:
        logger.error(f"Insights generation failed: {e}")
        return []
