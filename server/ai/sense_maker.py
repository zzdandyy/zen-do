"""Sense Maker LLM — v4 pipeline core.

Takes raw events for a time range + optional previous State Timeline,
calls the LLM once to produce: State Timeline (segments with time_range,
state_label, evidence) + Key Events.

The State Timeline is then used by the fan-out phase (Overview / Insights /
Markdown) for the daily report. Only the daily_final (00:01) is persisted
as ai.summary.daily; interim snapshots are kept in-memory via SnapshotCache.
"""

import json
import logging
from collections import Counter

from ai.client import call_llm_json
from ai.utils import local_time, parse_raw

logger = logging.getLogger(__name__)

# ── Notification grading (copied from hourly.py, self-contained) ──

_IMPORTANT_APPS = [
    '银行', '支付', '支付宝', 'alipay',
    '闹钟', '时钟', '日历', '天气',
    '滴滴', '铁路12306', '航旅', '航班',
    '企业微信', '钉钉', '飞书', 'teams',
]

_IMPORTANT_CONTENT = [
    '验证码', '支付', '¥', '￥', '快递', '航班',
    '医院', '挂号', '会议', '开会', '报销', '面试',
    'offer', '合同', '账单', '还款', '出差', '请假',
]

_ENTERTAINMENT_APPS = [
    'bilibili', 'B站', '抖音', '小红书', '微博', '知乎',
    '快手', '腾讯视频', '爱奇艺', '优酷',
    '斗鱼', '虎牙', '头条', '今日头条',
]


def _grade_notification(app: str, title: str, text: str) -> str:
    """Grade a notification: 'important', 'entertainment', or 'normal'."""
    combined = f"{title} {text}"
    if any(w in combined for w in _IMPORTANT_CONTENT):
        return 'important'
    if any(w.lower() in app.lower() for w in _IMPORTANT_APPS):
        return 'important'
    if any(w.lower() in app.lower() for w in _ENTERTAINMENT_APPS):
        return 'entertainment'
    return 'normal'


# ── Event formatting ─────────────────────────────────────────────

def format_event(e: dict) -> str | None:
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

        grade = _grade_notification(app, title, text)
        if grade == 'entertainment':
            return None  # Don't show in feed, counted in stats only

        prefix = "[重要]" if grade == 'important' else "[通知]"
        if title:
            line = f"{t}{prefix} {app}: {title}"
            if grade == 'important' and text:
                line += f" | {text}"
            return line
        elif text:
            return f"{t}{prefix} {app}: {text}"
        return f"{t}{prefix} {app}"

    elif event_type == "android.notification.removed":
        return None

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
        return None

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


# ── System Prompt ────────────────────────────────────────────────

SENSE_MAKER_SYSTEM_PROMPT = """你是 Zendo，用户的私人数据助理。你的任务是分析原始事件时间线，识别用户的行为状态切换点，语义标注每个时间段，找出关键事件。

## 输入格式

你会收到：
1. **机械统计** — Python 纯计算，仅供参考校准
2. **完整事件时间线** — 结构化原文，按时间排序
3. **[可选] 先前快照的 State Timeline** — 增量模式下，你只需要标注追加的新时段

## 你的任务

### 1. 找出状态切换点
自己判断用户的活动状态何时发生变化。常见状态包括但不限于：
- 深度睡眠 — 长时间无屏幕事件，步数不变，环境光极低
- 浅睡/午休 — 30分钟以上的连续熄屏/锁屏
- 晨间浏览 — 醒来后在床上刷手机（屏幕+通知+app切换）
- 通勤 — 步数激增 + 音乐播放 + WiFi切换
- 专注编码 — VS Code/Terminal 前台，Git 提交密集
- 碎片切换 — app在多个应用间快速切换，无持续性
- 休闲娱乐 — B站/抖音/小红书等娱乐app前台
- 用餐 — 中午/晚上时段，锁屏或静止，可能伴随外卖通知/支付
- 晚间休息 — 晚上屏幕关闭后的低活动状态

**不要按小时机械切分。** 一个状态可能持续数小时，也可能只有 15 分钟。

### 2. 给每个状态段贴标签
用简洁的中文标签（2-6 字），如"深度睡眠"、"通勤"、"专注编码"、"碎片切换"。

### 3. 提供证据
每个状态段列出 2-4 条支持的 evidence，直接引用具体事件类型和时间。

### 4. 找出关键事件
从时间线中挑出对用户有意义的事件：闹钟响了、重要通知、Git 提交集群、异常行为、长时间连续编码、大额消费、通话等。

## 原则

- **传感器是被动上报，不表示用户在操作。** 没有 screen_on/unlock 就不能说"刷手机"。手机在口袋步数也在涨，步数 ≥ 用户在走路
- **通知到达 ≠ 用户看到了。** 一条推送不代表"被打断"。你看到的是一连串事件，不一定有一条是用户操作
- **合上屏幕不等于午休。** 十几分钟的间隙可能只是离开电脑接水、去洗手间。只有 **30 分钟以上** 的连续熄屏/锁屏才可能是休息
- **用数据做合理推断，不脑补数据没有的事情**
- **对不确定的状态标注 confidence 为 medium 或 low**
- **不要逐条罗列事件。** 你要归纳行为模式

## 输出格式

严格 JSON（不要 Markdown 代码块）：

{
  "state_timeline": [
    {
      "time_range": "00:00-06:19",
      "state_label": "深度睡眠",
      "evidence": ["屏幕始终关闭", "步数无变化", "环境光持续 <10 lux"],
      "confidence": "high"
    }
  ],
  "key_events": [
    {"ts": "08:05", "event": "闹钟响了"},
    {"ts": "14:30-15:45", "event": "VS Code + Terminal 交替切换，可能在做部署调试"}
  ]
}"""


# ── Prompt builder ───────────────────────────────────────────────

def _build_sense_maker_prompt(
    start_local: str,
    end_local: str,
    events: list[dict],
    mechanical_stats: dict,
    previous_timeline: list[dict] | None = None,
) -> str:
    """Build the Sense Maker input prompt.

    Format (from docs/ai-pipeline-v4.md section 3):
    - Mechanical stats header (Python-computed, for reference)
    - Full raw event timeline (unfiltered, unsorted-skipped)
    - Optional: previous snapshot's State Timeline for incremental mode
    """
    parts = []

    # ── Mechanical stats ──
    parts.append("## 机械统计（Python 计算，仅供参考）")
    steps = mechanical_stats.get("steps", 0)
    parts.append(f"步数差值 ~{steps}（基于 cumulative_steps，传感器重启可能导致不连续）")
    parts.append(f"通知总数 {mechanical_stats.get('notification_count', 0)} 条")
    parts.append(f"Git 提交 {mechanical_stats.get('git_commits', 0)} 次")
    parts.append(f"编码 {mechanical_stats.get('coding_minutes', 0):.0f} 分钟")
    parts.append(f"屏幕 {mechanical_stats.get('screen_minutes', 0):.0f} 分钟")
    spent = mechanical_stats.get("total_spent", 0)
    if spent > 0:
        parts.append(f"消费 ¥{spent:.2f}")
    parts.append("")

    # ── Previous State Timeline (incremental mode) ──
    if previous_timeline:
        parts.append("## 先前快照的 State Timeline（已标注，不需要重复）")
        parts.append("下面是你之前标注过的状态段。你只需要分析 **新增时段** 的事件，")
        parts.append(f"标注{start_local} 之后的新段，然后 Append 到已有 Timeline。")
        parts.append("")
        parts.append(json.dumps(previous_timeline, ensure_ascii=False, indent=2))
        parts.append("")
        parts.append(f"--- 以下为新增时段 ({start_local} 之后) 的事件 ---")
        parts.append("")

    # ── Raw event timeline ──
    parts.append("## 事件时间线")
    parts.append("")
    # Sort chronologically (ascending)
    sorted_events = sorted(events, key=lambda e: e.get("timestamp", ""))
    lines = []
    for e in sorted_events:
        line = format_event(e)
        if line:
            lines.append(line)
    if lines:
        parts.append("\n".join(lines))
    else:
        parts.append("（无事件）")
    parts.append("")

    # ── Instruction ──
    if previous_timeline:
        parts.append(f"请只标注 {start_local} 之后新增的状态段。将新段 Append 到已有 Timeline 后面。")
    else:
        parts.append(f"请分析 {start_local} 到 {end_local} 的完整时间线，找出所有状态切换点。")
    parts.append("输出严格 JSON（不要代码块）。")

    return "\n".join(parts)


# ── Main entry point ─────────────────────────────────────────────

async def run_sense_maker(
    events: list[dict],
    start_local: str,
    end_local: str,
    mechanical_stats: dict,
    previous_timeline: list[dict] | None = None,
) -> dict:
    """Run the Sense Maker LLM once to produce State Timeline + Key Events.

    Args:
        events: Raw events in the time range (sorted chronologically or not —
                will be sorted internally).
        start_local: Start time label, e.g. "09:00"
        end_local: End time label, e.g. "12:00"
        mechanical_stats: Output of compute_stats(events) for calibration.
        previous_timeline: Previous snapshot's state_timeline (incremental mode).
                           If provided, the LLM only annotates new segments and
                           appends them.

    Returns:
        {"state_timeline": [...], "key_events": [...]}
        Each state_timeline entry: {time_range, state_label, evidence, confidence}
        Each key_event: {ts, event}
    """
    if not events:
        return {
            "state_timeline": previous_timeline or [],
            "key_events": [],
        }

    prompt = _build_sense_maker_prompt(
        start_local=start_local,
        end_local=end_local,
        events=events,
        mechanical_stats=mechanical_stats,
        previous_timeline=previous_timeline,
    )

    try:
        result = await call_llm_json(
            prompt,
            system=SENSE_MAKER_SYSTEM_PROMPT,
        )
    except Exception as e:
        logger.error(f"Sense Maker LLM call failed for {start_local}-{end_local}: {e}")
        # Return previous timeline if available, otherwise empty
        return {
            "state_timeline": previous_timeline or [],
            "key_events": [],
        }

    # Validate and normalize
    timeline = result.get("state_timeline", []) if isinstance(result, dict) else []
    key_events = result.get("key_events", []) if isinstance(result, dict) else []

    # If incremental mode, prepend previous timeline (LLM only returns new segments)
    if previous_timeline:
        timeline = previous_timeline + timeline

    return {
        "state_timeline": timeline,
        "key_events": key_events,
    }


# ── Snapshot cache ───────────────────────────────────────────────

class SnapshotCache:
    """In-memory cache for per-user-per-date snapshot state.

    Stores the accumulating state_timeline + key_events between snapshots.
    Only the 00:01 daily_final is persisted to DB; interim snapshots live here.
    If the server restarts, the next snapshot rebuilds from scratch (full-day).
    """

    def __init__(self):
        self._cache: dict[str, dict] = {}

    def _key(self, user_id: str, date_str: str) -> str:
        return f"{user_id}:{date_str}"

    def get(self, user_id: str, date_str: str) -> dict | None:
        """Get the current snapshot state for a user+date, or None."""
        return self._cache.get(self._key(user_id, date_str))

    def put(self, user_id: str, date_str: str, data: dict):
        """Store snapshot state (state_timeline + key_events)."""
        self._cache[self._key(user_id, date_str)] = data

    def invalidate(self, user_id: str, date_str: str):
        """Remove cached snapshot state."""
        self._cache.pop(self._key(user_id, date_str), None)
