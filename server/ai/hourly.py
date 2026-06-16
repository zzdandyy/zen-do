"""Hourly stats generation — AI-powered per-hour analysis.

Takes raw events for one hour + previous hourly blocks as context,
calls the LLM once to produce a structured JSON block.
Replaces ai.summary.interval entirely.
"""

import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta

from ai.client import call_llm_json, DEFAULT_MODEL
from ai.utils import local_time, local_date, parse_raw, LOCAL_TZ
from stats import compute_stats

logger = logging.getLogger(__name__)

# ── System Prompt ────────────────────────────────────────────

HOURLY_SYSTEM_PROMPT = """你是 Zendo 个人数据助手。你会收到用户过去一小时内的手机+电脑行为事件，以及前 1-2 小时的统计作为上下文。

请输出严格 JSON（不要 Markdown 代码块）:

{
  "narrative": "1-2 句中文，说清楚这个小时主要在做什么，有什么变化。跨小时的活动要体现连续性——如果前一个小时在写代码，本小时继续写，就说'继续xxx'",
  "hourly": {
    "steps_delta": 0,
    "coding_minutes": 0,
    "git_commits": 0,
    "notification_count": 0,
    "spent": 0.0,
    "screen_minutes": 0,
    "rest_minutes": 0
  },
  "cumulative": {
    "steps": 0,
    "coding_minutes": 0,
    "git_commits": 0,
    "notification_count": 0,
    "total_spent": 0.0,
    "screen_minutes": 0,
    "rest_minutes": 0
  },
  "top_apps": [
    {"name": "应用名", "minutes": 0}
  ],
  "git_commits": [
    {"ts": "HH:MM", "repo": "仓库名", "message": "commit message", "diff": "+N -M"}
  ],
  "important_notifications": [
    {"ts": "HH:MM", "app": "应用名", "title": "通知标题", "text": "通知内容"}
  ],
  "browser_visits": [
    {"ts": "HH:MM", "domain": "域名", "title": "页面标题"}
  ],
  "consumption_items": [
    {"ts": "HH:MM", "item": "商品/服务", "amount": 0.0, "category": "food/transport/shopping/entertainment/other"}
  ],
  "patterns": [
    {"type": "nap|commute|exercise|work_session", "start": "HH:MM", "end": "HH:MM", "description": "简述"}
  ]
}

## 用户画像
- 程序员，在深圳，需要通勤上班
- 桌面端用 VS Code / Terminal 写代码
- 手机日常：微信、B站、抖音、美团、浏览器

## 输入说明
你会收到:
1. 本小时时间窗口内的原始事件（已过滤噪声，按时间排列，每条带有 HH:MM 前缀）
2. 前 1-2 小时的统计块（包含 narrative + hourly + cumulative 数字 + 事件列表）
3. 上小时的 cumulative 数字

## 事件类型参考

[设备] 屏幕亮起 / 屏幕关闭 / 解锁 / 电量 N% 充电中/放电中 / 接通电源 / 断开电源
[亮度] N% (自动/手动)
[勿扰] 全部通知 / 优先打扰 / 勿扰 / 仅闹钟
[网络] WiFi 连接/断开 (SSID) / 蓝牙连接/断开 (设备名) / 耳机插入/拔出
[步数] 累计 N
[活动] 活动类型 (静止/步行/跑步/骑行/车载) 置信度 N% 持续 Ns
[位置] (lat, lng) 静止/移动中 Nm/s 精度 Nm
[环境] 光照 N lux
[使用] 前台App N 类别 N 上一app使用 Ns
[通知] 应用名: 通知标题 — 注意提取支付/银行/闹钟/天气等重要通知
[媒体] 播放状态 曲目
[截图] 新截图 (尺寸)
[通话] 类型 联系人 时长
[短信] 类型 号码: 内容
[git] 仓库: commit message (diff统计)
[终端] 命令
[文件] 编辑了 N 个文件 (扩展名)
[活跃] 前台App 窗口标题 停留 Ns
[浏览器] 页面标题/URL
[锁屏/解锁] 电脑锁屏/解锁
[系统] CPU N% 内存 N%
[消费] 商品 ¥金额 类别
[voice] 语音转录文本

## 规则
- 通知中出现支付/银行/美团/饿了么/闹钟/天气等请提取到 important_notifications
- 通知标题如果包含"支付"或"¥"，请分析消费金额和商品，写入 consumption_items
- 如果检测到连续息屏 > 15 分钟且环境光很暗，标记为 rest
- 如果步数持续增加 + WiFi 切换，标记为 commute
- 上下文连续性：如果前一个小时在做某事，本小时继续，请在 narrative 中体现
- **步数计算规则（重要）**：事件中的"累计 N"是手机传感器开机以来的累计值，不会在午夜清零。hours_delta = 本小时最后累计 - 本小时第一累计（保留正数，负数为-1视为0）。cumulative.steps 必须从当天 0 点开始算，不能用传感器累计值。如果前一个小时是前一天 23 点，cumulative 必须清零重新开始。
- **cumulative 计算**：cumulative = 上小时 cumulative + 本小时 hourly 增量。如果是当天第一个小时，上小时 cumulative 视为 0。
- 所有时间是北京时间 (UTC+8)"""


# ── Event formatting (migrated from summarizer.py) ────────────

def _format_event(e: dict) -> str | None:
    """Convert a single event to a human-readable Chinese line. Returns None if skipped."""
    event_type = e.get("event_type", "unknown")
    ts = local_time(e.get("timestamp", ""))
    t = f"{ts} " if ts else ""
    raw = parse_raw(e)

    # Device state
    if event_type == "android.device.boot":
        return f"{t}[设备] 开机"
    elif event_type == "android.device.shutdown":
        return f"{t}[设备] 关机"
    elif event_type == "android.device.screen_on":
        return f"{t}[设备] 屏幕亮起"
    elif event_type == "android.device.screen_off":
        return f"{t}[设备] 屏幕关闭"
    elif event_type == "android.device.unlock":
        return f"{t}[设备] 解锁"

    elif event_type == "android.device.battery":
        level = raw.get("level", "?")
        if isinstance(level, (int, float)):
            level = round(level * 100) if level <= 1 else round(level)
        charging = "充电中" if raw.get("charging") else "放电中"
        temp = raw.get("temperature_celsius")
        temp_str = f" {temp}°C" if temp is not None else ""
        return f"{t}[设备] 电量 {level}% {charging}{temp_str}"

    elif event_type == "android.device.power_connected":
        return f"{t}[设备] 接通电源"
    elif event_type == "android.device.power_disconnected":
        return f"{t}[设备] 断开电源"

    elif event_type == "android.device.brightness":
        level = raw.get("level")
        mx = raw.get("max", 255)
        auto = "自动" if raw.get("auto") else "手动"
        pct = round(level / mx * 100) if level and mx else "?"
        return f"{t}[亮度] {pct}% ({auto})"

    elif event_type == "android.device.dnd_changed":
        mode = raw.get("mode", "unknown")
        mode_map = {"all": "全部通知", "priority": "优先打扰", "none": "勿扰", "alarms": "仅闹钟"}
        return f"{t}[勿扰] {mode_map.get(mode, mode)}"

    # Network
    elif event_type == "android.network.wifi_connected":
        ssid = raw.get("ssid", "")
        return f"{t}[网络] WiFi 连接: {ssid}" if ssid else f"{t}[网络] WiFi 连接"
    elif event_type == "android.network.wifi_disconnected":
        return f"{t}[网络] WiFi 断开"
    elif event_type == "android.network.bluetooth_connected":
        dev = raw.get("device_name", "") or raw.get("device_type", "设备")
        return f"{t}[网络] 蓝牙连接: {dev}"
    elif event_type == "android.network.bluetooth_disconnected":
        dev = raw.get("device_name", "设备")
        return f"{t}[网络] 蓝牙断开: {dev}"
    elif event_type == "android.network.headphone_plug":
        return f"{t}[网络] 耳机插入: {raw.get('type', '耳机')}"
    elif event_type == "android.network.headphone_unplug":
        return f"{t}[网络] 耳机拔出: {raw.get('type', '耳机')}"

    # Sensors
    elif event_type == "android.sensor.steps":
        return f"{t}[步数] 累计 {raw.get('cumulative_steps', '?')}"
    elif event_type == "android.sensor.activity":
        atype = raw.get("type", "未知")
        conf = raw.get("confidence")
        return f"{t}[活动] {atype}" + (f" 置信度 {conf}%" if conf is not None else "")
    elif event_type == "android.sensor.ambient":
        light = raw.get("light_lux")
        return f"{t}[环境] 光照 {light} lux" if light is not None else None
    elif event_type == "android.location.position":
        lat, lng = raw.get("lat"), raw.get("lng")
        if lat is not None and lng is not None:
            moving = "移动中" if raw.get("is_moving") else "静止"
            speed = raw.get("speed_mps")
            parts = [f"({lat:.4f}, {lng:.4f})", moving]
            if speed is not None and speed > 0:
                parts.append(f"{speed:.1f}m/s")
            return f"{t}[位置] {', '.join(parts)}"

    # Interactions
    elif event_type == "android.usage.foreground":
        app = raw.get("app_name", "") or raw.get("package_name", "")
        prev_dur = raw.get("previous_duration_s")
        parts = [f"前台: {app}"]
        if prev_dur is not None:
            parts.append(f"上一app使用 {prev_dur}s")
        return f"{t}[使用] {', '.join(parts)}"

    elif event_type == "android.notification.posted":
        app = raw.get("app_name", "") or raw.get("package_name", "")
        title = (raw.get("title", "") or raw.get("ticker", "") or "")[:120]
        text = (raw.get("text", "") or "")[:80]
        if title:
            return f"{t}[通知] {app}: {title}" + (f" | {text}" if text else "")
        elif text:
            return f"{t}[通知] {app}: {text}"
        return f"{t}[通知] {app}"

    elif event_type == "android.notification.removed":
        return None  # noise, skip for AI

    # Media
    elif event_type == "android.media.playback":
        pkg = raw.get("package_name", "")
        title = raw.get("title", "")[:60]
        state = raw.get("state", "")
        return f"{t}[媒体] {pkg}: {title} ({state})" if state else f"{t}[媒体] {pkg}: {title}"
    elif event_type == "android.media.screenshot":
        w, h = raw.get("width"), raw.get("height")
        return f"{t}[截图] 新截图 {w}x{h}" if w and h else f"{t}[截图] 新截图"
    elif event_type == "android.media.camera_photo":
        w, h = raw.get("width"), raw.get("height")
        return f"{t}[拍照] 新照片 {w}x{h}" if w and h else f"{t}[拍照] 新照片"
    elif event_type == "android.clipboard.copy":
        length = raw.get("length", 0)
        preview = (raw.get("text_preview", "") or "")[:80]
        return f"{t}[剪贴板] 复制 ({length}字): {preview}"

    # Communication
    elif event_type == "android.telephony.call":
        ctype = raw.get("type", "call")
        contact = raw.get("contact_name", "") or raw.get("number", "未知")
        dur = raw.get("duration_s")
        return f"{t}[通话] {ctype} {contact}" + (f" {dur}s" if dur else "")
    elif event_type == "android.telephony.sms":
        stype = raw.get("type", "sms")
        addr = raw.get("address", "") or raw.get("contact_name", "")
        body = (raw.get("body", "") or "")[:80]
        return f"{t}[短信] {stype} {addr}: {body}"

    # System
    elif event_type in ("android.app.installed", "android.app.removed", "android.app.updated"):
        pkg = raw.get("package_name", "")
        action = {"android.app.installed": "安装", "android.app.removed": "卸载", "android.app.updated": "更新"}[event_type]
        return f"{t}[应用] {action}: {pkg}"

    # Desktop
    elif event_type in ("desktop.git.commit", "desktop.git.merge"):
        msg = raw.get("message", "")
        repo = raw.get("repo", "").split("/")[-1] if raw.get("repo") else ""
        diff_stat = raw.get("diff_stat", "")
        diff_str = f" ({diff_stat})" if diff_stat else ""
        action = "merge" if "merge" in event_type else "commit"
        return f"{t}[git] {repo}: {action} - {msg}{diff_str}"

    elif event_type == "desktop.file.edit":
        count = raw.get("count", len(raw.get("files", [])))
        files = raw.get("files", [])
        if files:
            exts = set()
            for f in files:
                _, _, ext = f.rpartition(".")
                if ext and len(ext) <= 10 and "/" not in ext:
                    exts.add(ext)
            if exts:
                ext_list = ", ".join(sorted(exts)[:8])
                return f"{t}[文件] 编辑了 {count} 个文件 ({ext_list})"
        return f"{t}[文件] 编辑了 {count} 个文件"

    elif event_type == "desktop.app.foreground":
        app = raw.get("app_name", "")
        title = raw.get("window_title", "")[:80]
        dur = raw.get("duration_s")
        ide_project = raw.get("ide_project", "")
        parts = [f"前台: {app}"]
        if ide_project:
            parts.append(f"项目: {ide_project}")
        if title:
            parts.append(f"窗口: {title}")
        if dur is not None:
            parts.append(f"停留 {dur}s")
        return f"{t}[活跃] {', '.join(parts)}"

    elif event_type == "desktop.clipboard.copy":
        length = raw.get("length", 0)
        preview = (raw.get("text_preview", "") or "")[:80]
        return f"{t}[剪贴板] 复制 ({length}字): {preview}"

    elif event_type == "desktop.system.lock":
        return f"{t}[锁屏] 电脑锁屏"
    elif event_type == "desktop.system.unlock":
        return f"{t}[解锁] 电脑解锁"
    elif event_type == "desktop.system.stats":
        cpu, mem = raw.get("cpu_percent"), raw.get("memory_percent")
        parts = []
        if cpu is not None and cpu >= 0:
            parts.append(f"CPU {cpu}%")
        if mem is not None and mem >= 0:
            parts.append(f"内存 {mem}%")
        return f"{t}[系统] {', '.join(parts)}" if parts else None

    elif event_type == "desktop.browser.visit":
        url = raw.get("url", "")[:100]
        title = raw.get("title", "")[:80]
        dur_ms = raw.get("duration_ms")
        dur_str = f" 停留 {dur_ms / 1000:.0f}s" if dur_ms else ""
        return f"{t}[浏览器] {title or url}{dur_str}"

    elif event_type == "desktop.browser.idle":
        state = raw.get("state", "")
        return None  # noise for AI

    elif event_type == "desktop.network.wifi_connected":
        ssid = raw.get("ssid", "")
        return f"{t}[WiFi] 电脑连接: {ssid}" if ssid else f"{t}[WiFi] 电脑WiFi连接"
    elif event_type == "desktop.network.wifi_disconnected":
        return f"{t}[WiFi] 电脑WiFi断开"

    elif event_type == "desktop.bluetooth.devices":
        count = raw.get("device_count", 0)
        return f"{t}[蓝牙] 电脑连接 {count} 个设备"
    elif event_type == "desktop.usb.devices":
        count = raw.get("device_count", 0)
        return f"{t}[USB] 电脑连接 {count} 个设备"
    elif event_type == "desktop.media.playback":
        source = raw.get("source", "")
        title = raw.get("title", "")[:80]
        artist = raw.get("artist", "")
        return f"{t}[音乐] {source}: {title}" + (f" by {artist}" if artist else "")

    # Voice
    elif event_type == "mobile.voice":
        transcript = raw.get("transcript", "")[:200]
        dur = raw.get("duration_s")
        return f"{t}[voice]" + (f" ({dur}s)" if dur else "") + f" {transcript}"

    # AI parsed
    elif event_type == "ai.parsed":
        rt = raw.get("result_type", "")
        d = raw.get("data", {})
        if rt == "consumption":
            item = d.get("item", "")
            amount = d.get("amount")
            cat = d.get("category", "other")
            return f"{t}[消费] {item} ¥{amount} ({cat})" if amount else f"{t}[消费] {item} ({cat})"
        elif rt == "todo":
            return f"{t}[TODO] {d.get('title', '')}"
        elif rt == "note":
            return f"{t}[笔记] {d.get('content', '')[:100]}"
        elif rt == "command":
            return f"{t}[命令] {d.get('action', '')} -> {d.get('target', '')}"

    # AI summaries — skip, they're output not input
    elif event_type.startswith("ai.summary."):
        return None
    elif event_type == "ai.stats.hourly":
        return None

    # Catch-all
    else:
        raw_str = json.dumps(raw, ensure_ascii=False)[:120] if raw else ""
        return f"{t}[{event_type}] {raw_str}"


def _format_events_for_prompt(events: list[dict]) -> str:
    """Format signal events into a compact text block for AI prompt."""
    lines = []
    for e in events:
        line = _format_event(e)
        if line:
            lines.append(line)
    return "\n".join(lines)


def _format_previous_hour_block(block: dict | None) -> str:
    """Format a previous hourly_stats block as context for the AI."""
    if not block:
        return "(无，这是当天的第一个小时)"

    parts = []
    parts.append(f"前小时 narrative: {block.get('narrative', '')}")
    parts.append(f"前小时 cumulative: {json.dumps(block.get('cumulative', {}), ensure_ascii=False)}")

    commits = block.get("git_commits", [])
    if commits:
        parts.append(f"前小时 git 提交: {json.dumps(commits, ensure_ascii=False)}")

    notifs = block.get("important_notifications", [])
    if notifs:
        parts.append(f"前小时重要通知: {json.dumps(notifs, ensure_ascii=False)}")

    return "\n".join(parts)


# ── Main entry point ──────────────────────────────────────────

@dataclass
class HourlyResult:
    """Result of hourly AI generation."""
    date: str
    hour: int
    window_start: str
    window_end: str
    event_count: int
    noise_count: int
    hourly: dict
    cumulative: dict
    narrative: str
    top_apps: list[dict]
    git_commits: list[dict]
    important_notifications: list[dict]
    browser_visits: list[dict]
    consumption_items: list[dict]
    patterns: list[dict]
    raw_stats: dict


async def generate_hourly_stats(
    events: list[dict],
    hour: int,
    date_str: str,
    window_start: str,
    window_end: str,
    prev_blocks: list[dict],  # previous ai.stats.hourly blocks (0-2)
    signal_count: int,
    noise_count: int,
) -> HourlyResult | None:
    """Generate AI-powered hourly stats.

    Args:
        events: signal events (after noise filtering) for this hour
        hour: 0-23 local hour
        date_str: YYYY-MM-DD
        window_start: ISO timestamp of window start
        window_end: ISO timestamp of window end
        prev_blocks: previous 1-2 ai.stats.hourly blocks for context
        signal_count: number of signal events before noise filtering
        noise_count: number of noise events filtered out
    """
    if not events:
        # Empty hour: no AI call, return minimal block
        prev_cumulative = prev_blocks[-1].get("cumulative", {}) if prev_blocks else {}
        return HourlyResult(
            date=date_str,
            hour=hour,
            window_start=window_start,
            window_end=window_end,
            event_count=0,
            noise_count=noise_count,
            hourly={"steps_delta": 0, "coding_minutes": 0, "git_commits": 0,
                     "notification_count": 0, "spent": 0.0, "screen_minutes": 0, "rest_minutes": 0},
            cumulative=prev_cumulative,
            narrative="",
            top_apps=[],
            git_commits=[],
            important_notifications=[],
            browser_visits=[],
            consumption_items=[],
            patterns=[],
            raw_stats=compute_stats(events),
        )

    # Build prompt
    events_text = _format_events_for_prompt(events)
    prev_context = ""
    for i, blk in enumerate(prev_blocks[-2:]):  # last 2 blocks
        prev_context += f"\n--- 前第 {len(prev_blocks) - i} 个小时的统计 ---\n"
        prev_context += _format_previous_hour_block(blk)

    prev_cumulative = prev_blocks[-1].get("cumulative", {}) if prev_blocks else {}

    prompt = f"""时间窗口: {date_str} {hour:02d}:00 - {hour:02d}:59 (北京时间)
本小时事件数: {len(events)} (过滤噪声 {noise_count} 条)

前几个小时统计 (上下文):
{prev_context if prev_context else '(无，这是当天的第一个小时)'}

上小时累计数字:
{json.dumps(prev_cumulative, ensure_ascii=False)}

本小时事件:
{events_text}

请生成本小时的结构化统计 JSON。"""

    try:
        result = await call_llm_json(
            prompt,
            system=HOURLY_SYSTEM_PROMPT,
            model=DEFAULT_MODEL,
            max_tokens=2048,
        )
    except Exception as e:
        logger.error(f"Hourly AI call failed for {date_str} H{hour}: {e}")
        return None

    return HourlyResult(
        date=date_str,
        hour=hour,
        window_start=window_start,
        window_end=window_end,
        event_count=signal_count,
        noise_count=noise_count,
        hourly=result.get("hourly", {}),
        cumulative=result.get("cumulative", prev_cumulative),
        narrative=result.get("narrative", ""),
        top_apps=result.get("top_apps", []),
        git_commits=result.get("git_commits", []),
        important_notifications=result.get("important_notifications", []),
        browser_visits=result.get("browser_visits", []),
        consumption_items=result.get("consumption_items", []),
        patterns=result.get("patterns", []),
        raw_stats=compute_stats(events),
    )


def hourly_result_to_dict(r: HourlyResult) -> dict:
    """Convert HourlyResult to a dict for DB storage."""
    return {
        "date": r.date,
        "hour": r.hour,
        "window": {"start": r.window_start, "end": r.window_end},
        "event_count": r.event_count,
        "noise_count": r.noise_count,
        "hourly": r.hourly,
        "cumulative": r.cumulative,
        "narrative": r.narrative,
        "top_apps": r.top_apps,
        "git_commits": r.git_commits,
        "important_notifications": r.important_notifications,
        "browser_visits": r.browser_visits,
        "consumption_items": r.consumption_items,
        "patterns": r.patterns,
        "raw_stats": r.raw_stats,
    }
