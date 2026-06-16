"""Hourly stats generation — AI-powered per-hour analysis.

Takes raw events for one hour + previous hourly blocks as context,
calls the LLM once to produce a structured JSON block.
Replaces ai.summary.interval entirely.
"""

import json
import logging
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta

from ai.client import call_llm_json
from ai.utils import local_time, local_date, parse_raw, LOCAL_TZ
from stats import compute_stats

logger = logging.getLogger(__name__)

# ── Consumption extraction (Phase 1) ──────────────────────────

# Amount patterns — ordered by specificity
_AMOUNT_PATTERNS = [
    (re.compile(r'¥\s*(\d+(?:\.\d{1,2})?)'), 1),       # ¥22.00
    (re.compile(r'￥\s*(\d+(?:\.\d{1,2})?)'), 1),       # ￥22.00
    (re.compile(r'(\d+(?:\.\d{1,2})?)\s*元'), 1),        # 22元
]

_APP_WORDS = [
    '微信', '美团', '饿了么', '淘宝', '京东', '拼多多', '滴滴',
    '星巴克', '麦当劳', '肯德基', '瑞幸',
    '支付宝', 'alipay', '云闪付', 'Apple Pay',
]

_ACTION_WORDS = ['支付', '付款', '扣款', '账单', '消费', '交易成功', '¥', '￥']

# ── Notification grading (Phase 2) ────────────────────────────

_IMPORTANT_APPS = [
    '银行', '支付', '支付宝', 'alipay',
    '闹钟', '时钟', '日历', '天气',
    '滴滴', '铁路12306', '航旅', '航班',
    '企业微信', '钉钉', '飞书', 'teams',
]

_IMPORTANT_CONTENT = [
    '验证码', '支付', '¥', '￥', '快递', '航班',
    '医院', '挂号', '会议', '开会', '提醒', '报销', '面试',
    'offer', '合同', '账单', '还款', '出差', '请假',
]

_ENTERTAINMENT_APPS = [
    'bilibili', 'B站', '抖音', '小红书', '微博', '知乎',
    '快手', '腾讯视频', '爱奇艺', '优酷',
    '斗鱼', '虎牙', '头条', '今日头条',
]


def _grade_notification(app: str, title: str, text: str) -> str:
    """Grade a notification: 'important', 'entertainment', or 'normal'.

    Important: app in IMPORTANT_APPS or content matches IMPORTANT_CONTENT.
    Entertainment: app in ENTERTAINMENT_APPS.
    Normal: everything else (including unknown WeChat messages).
    """
    combined = f"{title} {text}"
    # Check important content first (catches payments across any app)
    if any(w in combined for w in _IMPORTANT_CONTENT):
        return 'important'
    # Check important apps
    if any(w.lower() in app.lower() for w in _IMPORTANT_APPS):
        return 'important'
    # Check entertainment
    if any(w.lower() in app.lower() for w in _ENTERTAINMENT_APPS):
        return 'entertainment'
    return 'normal'


def _extract_consumption(app_name: str, title: str, text: str) -> dict | None:
    """Try to extract consumption info from a notification.

    Returns:
        {"item": str, "amount": float} — confirmed with amount
        {"item": str, "amount": None} — ambiguous, needs flash fallback
        None — not consumption-related
    """
    combined = f"{app_name} {title} {text}"

    # Must hit both app words and action words
    hit_app = any(w in combined for w in _APP_WORDS)
    hit_action = any(w in combined for w in _ACTION_WORDS)
    if not (hit_app and hit_action):
        return None

    # Try amount extraction
    for pattern, group_idx in _AMOUNT_PATTERNS:
        m = pattern.search(combined)
        if m:
            try:
                amount = float(m.group(group_idx))
                # Build item name from the best available field
                item = title.strip() or text.strip()[:40] or app_name
                # Strip common suffixes
                for suffix in [' - 支付', ' 支付', ' - 付款', ' 付款']:
                    item = item.replace(suffix, '')
                return {"item": item, "amount": amount}
            except (ValueError, IndexError):
                pass

    # Hit keywords but no amount → flash fallback
    item = title.strip() or text.strip()[:40] or app_name
    return {"item": item, "amount": None}  # None means "needs flash"


async def _batch_resolve_consumption(pending: list[dict]) -> list[dict]:
    """Resolve ambiguous consumption items via a single flash call."""
    if not pending:
        return []

    items_text = "\n".join(
        f"{i+1}. {item['app']}: {item['title']}"
        for i, item in enumerate(pending)
    )
    prompt = (
        "以下是几条可能涉及消费的通知，请提取消费信息:\n\n"
        f"{items_text}\n\n"
        '请输出 JSON: [{"item": "商品/服务名", "amount": 金额, "index": 序号}]，'
        '无金额或非消费的填 amount: 0'
    )

    try:
        result = await call_llm_json(
            prompt,
            system="你是消费数据提取工具。只输出 JSON，不要任何解释。",
        )
        # Filter out items with amount 0 or missing amount
        return [
            {"item": r.get("item", ""), "amount": r["amount"]}
            for r in result
            if r.get("amount", 0) > 0
        ]
    except Exception as e:
        logger.warning(f"Batch flash consumption failed: {e}")
        return []

# ── System Prompt ────────────────────────────────────────────

HOURLY_SYSTEM_PROMPT = """你是用户的私人数据助理，像 Apple Health 或 Oura 的摘要那样——用词干净、有归纳性、不带道德评判。

你会收到用户过去一小时内手机+电脑的结构化数据，以及前 1-2 小时的上下文。请用 1-2 句中文概括用户本小时的活动节奏。

输出严格 JSON（不要 Markdown 代码块）:

{
  "narrative": "1-2 句中文，概括本小时的活动节奏",
  "patterns": [
    {"type": "nap|commute|exercise|work_session|fragmented", "start": "HH:MM", "end": "HH:MM", "description": "发生了什么"}
  ]
}

## 归纳原则

1. 先读时间线，再归纳节奏
  - 活动的先后顺序很重要。步数可能是集中通勤，也可能是分散走动
  - 好："八点多出门，走了七百多步到公司，路上用网易云听歌"
  - 差："一边听音乐一边移动，步数增加七百余步"
  - 好："到工位后开始写代码，提交了 4 个版本"
  - 差："打开了 VS Code，又看了微信，然后切回 VS Code"

2. 客观陈述，不评判不脑补
  - 好："屏幕持续亮着但无明显操作"
  - 差："瞎划拉"、"磨蹭"、"躺平"
  - 好："凌晨仍在浏览手机"
  - 差："熬夜晚睡，自制力差"

3. 上下文自然衔接
  - 上一段为空或'睡眠中' → "清晨醒来后..."、"早晨开始活动..."
  - 上一段在编码 → "继续项目开发..."、"延续上午的编码节奏..."
  - 从静止到移动 → "出门步行..."、"开始通勤..."

4. 场景归纳（可以提具体 App，但不要流水账式罗列）
  - Git 提交 + VS Code/Terminal 持续前台 → "开发"或"编码"
  - 步数增加 + 音乐/地图应用 → "通勤"
  - 屏幕熄灭 + 步数为零 → "休息"或"睡眠"
  - 多个轻量应用短时切换 → 概括为"浏览"或"消遣"，可提及主要 App

## 禁止
- "据统计"、"数据表明"、"根据数据显示"
- "心流"、"碎片化"、"通知轰炸"、"注意力质量"
- 机械复用上文的句式（不要每小时都"继续..."）
- 流水账式罗列（"先打开A，又打开B，再打开C"）—— 提炼节奏而非枚举动作

## 用户画像
- 程序员，深圳，桌面端 VS Code / Terminal 为主
- 手机常用：微信、B站、抖音、美团、浏览器"""


# ── Data extraction helpers (Phase 3) ──────────────────────────

def _extract_git_commits(events: list[dict]) -> list[dict]:
    """Extract git commits directly from raw events (no LLM needed)."""
    commits = []
    for e in events:
        if e.get("event_type") not in ("desktop.git.commit", "desktop.git.merge"):
            continue
        raw = parse_raw(e)
        ts = local_time(e.get("timestamp", ""))
        repo = (raw.get("repo", "") or "").split("/")[-1]
        commits.append({
            "ts": ts,
            "repo": repo,
            "message": raw.get("message", "")[:200],
            "diff": raw.get("diff_stat", ""),
        })
    return commits


def _extract_browser_visits(events: list[dict]) -> list[dict]:
    """Extract browser visits directly from raw events (no LLM needed)."""
    visits = []
    for e in events:
        if e.get("event_type") != "desktop.browser.visit":
            continue
        raw = parse_raw(e)
        ts = local_time(e.get("timestamp", ""))
        url = raw.get("url", "")
        domain = ""
        try:
            from urllib.parse import urlparse
            host = urlparse(url).hostname or ""
            if host.startswith("www."):
                host = host[4:]
            domain = host
        except Exception:
            pass
        visits.append({
            "ts": ts,
            "domain": domain,
            "title": (raw.get("title", "") or "")[:120],
        })
    return visits


def _build_grouped_prompt(
    date_str: str,
    hour: int,
    event_count: int,
    noise_count: int,
    hourly_stats: dict,
    cumulative: dict,
    top_apps: list[dict],
    git_commits: list[dict],
    browser_visits: list[dict],
    top_browser: list[dict],
    important_notifications: list[dict],
    notification_stats: str,
    consumption_confirmed: list[dict],
    prev_blocks: list[dict],
    events: list[dict],
) -> str:
    """Build the new grouped-dimension prompt for hourly AI analysis."""

    parts = []
    parts.append(f"时间窗口: {date_str} {hour:02d}:00-{hour:02d}:59 (北京时间)")
    parts.append(f"事件: {event_count} 条")
    parts.append("")

    # ── Raw event timeline FIRST (AI should read this for sequence) ──
    events_text = _format_events_for_prompt(events)
    if events_text:
        parts.append("## 事件时间线 (按时间排序)")
        parts.append(events_text)
        parts.append("")

    # ── Known data table (for numeric confirmation) ──
    parts.append("## 数值汇总 (精确，用于核对)")
    parts.append(f"| 指标 | 本小时 | 今日累计 |")
    parts.append(f"|------|--------|----------|")
    parts.append(f"| 步数 | +{hourly_stats['steps_delta']} | {cumulative['steps']} |")
    parts.append(f"| 编码 | {hourly_stats['coding_minutes']}min | {cumulative['coding_minutes']}min |")
    parts.append(f"| 屏幕 | {hourly_stats['screen_minutes']}min | {cumulative['screen_minutes']}min |")
    parts.append(f"| 消费 | ¥{hourly_stats['spent']:.2f} | ¥{cumulative['total_spent']:.2f} |")
    parts.append(f"| 通知 | {hourly_stats['notification_count']}条 | {cumulative['notification_count']}条 |")
    parts.append(f"| 休息 | {int(hourly_stats['rest_minutes'])}min | {cumulative['rest_minutes']}min |")
    parts.append("")

    # ── Mobile ──
    parts.append("## 📱 手机")
    if top_apps:
        app_str = " | ".join(f"{a['name']} {a['minutes']}min" for a in top_apps[:5])
        parts.append(f"前台应用: {app_str}")
    if notification_stats:
        parts.append(f"通知统计: {notification_stats}")
    if important_notifications:
        parts.append(f"重要通知 ({len(important_notifications)}条):")
        for n in important_notifications:
            parts.append(f"  {n['ts']} {n['app']}: {n['title']}" + (f" | {n['text']}" if n.get('text') else ""))
    if consumption_confirmed:
        parts.append(f"消费 ({len(consumption_confirmed)}条):")
        for c in consumption_confirmed:
            parts.append(f"  {c.get('item', '?')} ¥{c.get('amount', 0):.2f}")
    parts.append("")

    # ── Desktop ──
    parts.append("## 💻 桌面")
    if git_commits:
        parts.append(f"Git ({len(git_commits)} commits):")
        for gc in git_commits:
            parts.append(f"  {gc['ts']} {gc['repo']}: {gc['message']}" + (f" ({gc['diff']})" if gc.get('diff') else ""))
    else:
        parts.append("Git: 无")
    if browser_visits:
        domains = set(v['domain'] for v in browser_visits if v['domain'])
        if domains:
            parts.append(f"浏览器: {', '.join(domains)}")
    elif top_browser:
        browser_str = " | ".join(f"{b['domain']} {b['minutes']}min" for b in top_browser[:5])
        parts.append(f"浏览器: {browser_str}")
    parts.append("")

    # ── Patterns (system hints, not conclusions) ──
    # Collect from previous patterns in hourly blocks
    sys_hints = []
    if git_commits and hourly_stats['steps_delta'] == 0:
        git_repos = set(gc['repo'] for gc in git_commits)
        sys_hints.append(f"- [前台固化] 持续编码 + {len(git_commits)} 次 git 提交 ({', '.join(git_repos)})")
    if hourly_stats['steps_delta'] == 0:
        sys_hints.append(f"- [物理静止] 步数增量 0，未发生移动")
    if hourly_stats['steps_delta'] > 100:
        sys_hints.append(f"- [移动中] 步数增量 {hourly_stats['steps_delta']}")

    # Detect potential nap/rest: lock screen / screen_off followed by no unlock in this hour
    # Sort chronologically — events from query_range_all are DESC (newest first)
    sorted_events = sorted(events, key=lambda e: e.get("timestamp", ""))
    has_lock_no_unlock = False
    for e in sorted_events:
        if e.get("event_type") in ("desktop.system.lock", "android.device.screen_off"):
            has_lock_no_unlock = True
        elif e.get("event_type") in ("desktop.system.unlock", "android.device.screen_on", "android.device.unlock"):
            has_lock_no_unlock = False
    if has_lock_no_unlock:
        sys_hints.append(f"- [潜在休息] 检测到锁屏/熄屏后无唤醒事件，可能是午休或小憩")

    if sys_hints:
        parts.append("## 🔗 关键行为聚类 (系统聚合特征，供你推导)")
        parts.extend(sys_hints)
        parts.append("")

    # ── Previous hour context ──
    if prev_blocks:
        prev = prev_blocks[-1]
        parts.append("## 📝 上小时上下文")
        parts.append(f"  {prev.get('hour', '?')}:00 — {prev.get('narrative', '')}")
        parts.append(f"  上小时累计: {json.dumps(prev.get('cumulative', {}), ensure_ascii=False)}")
        parts.append("")

    parts.append("请基于事件时间线理解活动顺序，用数值汇总核对，生成本小时的 JSON (只输出 narrative + patterns)。")

    return "\n".join(parts)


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

        # Phase 1: Try consumption extraction first
        consumption = _extract_consumption(app, title, text)
        if consumption is not None:
            if consumption["amount"] is not None:
                return f"{t}[消费] {consumption['item']} ¥{consumption['amount']:.2f}"
            else:
                return f"{t}[消费-待确认] {app}: {title}"

        # Phase 2: Grade importance
        grade = _grade_notification(app, title, text)
        if grade == 'entertainment':
            return None  # Don't show in feed, counted in stats only

        # Important or normal — both shown, but important gets full text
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


def _pre_extract_consumption(events: list[dict]) -> tuple[list[dict], list[dict]]:
    """Pre-scan notification events for consumption data.
    Returns (confirmed_items, pending_items_for_flash).
    """
    confirmed = []
    pending = []
    for e in events:
        if e.get("event_type") != "android.notification.posted":
            continue
        raw = parse_raw(e)
        app = raw.get("app_name", "") or raw.get("package_name", "")
        title = (raw.get("title", "") or raw.get("ticker", "") or "")[:120]
        text = (raw.get("text", "") or "")[:80]
        result = _extract_consumption(app, title, text)
        if result is None:
            continue
        if result["amount"] is not None:
            confirmed.append({"item": result["item"], "amount": result["amount"]})
        else:
            pending.append({"app": app, "title": title, "text": text})
    return confirmed, pending


def _build_notification_stats(events: list[dict]) -> tuple[list[dict], str]:
    """Build important notification list and per-app stats from raw events.

    Returns (important_notifications, stats_line).
    important_notifications: list of {ts, app, title, text} for important ones.
    stats_line: "31条: 微信(12), B站(8), ..."
    """
    from collections import Counter
    app_counts: Counter = Counter()
    important = []
    for e in events:
        if e.get("event_type") != "android.notification.posted":
            continue
        raw = parse_raw(e)
        app = raw.get("app_name", "") or raw.get("package_name", "")
        title = (raw.get("title", "") or raw.get("ticker", "") or "")[:120]
        text = (raw.get("text", "") or "")[:80]

        # Skip consumption notifications (handled by Phase 1)
        if _extract_consumption(app, title, text) is not None:
            continue

        app_counts[app] += 1
        grade = _grade_notification(app, title, text)
        if grade == 'important':
            ts = local_time(e.get("timestamp", ""))
            important.append({"ts": ts, "app": app, "title": title, "text": text})

    # Build stats line
    top = [f"{a}({c})" for a, c in app_counts.most_common(10)]
    remaining = sum(c for _, c in app_counts.most_common()[10:])
    if remaining:
        top.append(f"其他({remaining})")
    stats_line = f"{sum(app_counts.values())}条: {', '.join(top)}" if top else "0条"

    return important, stats_line


def _format_events_for_prompt(events: list[dict]) -> str:
    """Format signal events into a compact text block for AI prompt."""
    lines = []
    for e in events:
        line = _format_event(e)
        if line:
            lines.append(line)
    return "\n".join(lines)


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
    sleep_stats: dict | None = None,  # pre-computed sleep from extended window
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

    # Phase 1: Pre-extract consumption before AI call
    consumption_confirmed, consumption_pending = _pre_extract_consumption(events)
    if consumption_pending:
        flash_resolved = await _batch_resolve_consumption(consumption_pending)
        consumption_confirmed.extend(flash_resolved)

    # Phase 2: Grade notifications — Python handles importance, LLM doesn't
    important_notifications, notification_stats = _build_notification_stats(events)

    # Phase 3: Compute exact stats in Python
    prev_step_raw = sleep_stats.get("prev_step_raw", 0) if sleep_stats else 0
    raw_stats = compute_stats(events, prev_step_raw=prev_step_raw)
    # Override total_spent with Phase 1 consumption extraction
    raw_stats["total_spent"] = sum(c.get("amount", 0) for c in consumption_confirmed)
    # Override sleep stats from extended window (cross-midnight detection)
    if sleep_stats:
        raw_stats["sleep_hours"] = sleep_stats.get("sleep_hours", 0.0)
        raw_stats["nap_hours"] = sleep_stats.get("nap_hours", 0.0)
        raw_stats["idle_segments"] = sleep_stats.get("idle_segments", [])
    prev_cumulative = prev_blocks[-1].get("cumulative", {}) if prev_blocks else {}

    # Compute hourly stats from raw_stats
    hourly_stats = {
        "steps_delta": raw_stats.get("steps", 0),
        "coding_minutes": raw_stats.get("coding_minutes", 0),
        "git_commits": raw_stats.get("git_commits", 0),
        "notification_count": raw_stats.get("notification_count", 0),
        "spent": raw_stats.get("total_spent", 0.0),
        "screen_minutes": raw_stats.get("screen_minutes", 0),
        "rest_minutes": raw_stats.get("sleep_hours", 0.0) * 60 + raw_stats.get("nap_hours", 0.0) * 60,
    }

    # Compute cumulative = prev + this hour
    cumulative = {
        "steps": prev_cumulative.get("steps", 0) + hourly_stats["steps_delta"],
        "coding_minutes": prev_cumulative.get("coding_minutes", 0) + hourly_stats["coding_minutes"],
        "git_commits": prev_cumulative.get("git_commits", 0) + hourly_stats["git_commits"],
        "notification_count": prev_cumulative.get("notification_count", 0) + hourly_stats["notification_count"],
        "total_spent": round(prev_cumulative.get("total_spent", 0.0) + hourly_stats["spent"], 2),
        "screen_minutes": prev_cumulative.get("screen_minutes", 0) + hourly_stats["screen_minutes"],
        "rest_minutes": max(prev_cumulative.get("rest_minutes", 0), hourly_stats["rest_minutes"]),
    }

    # Extract git commits and browser visits directly from events (not LLM)
    git_commits = _extract_git_commits(events)
    browser_visits = _extract_browser_visits(events)

    # Extract app usage and other aggregations for the prompt
    top_apps = raw_stats.get("top_apps", [])
    top_browser = raw_stats.get("top_browser_domains", [])

    # Build grouped prompt
    prompt = _build_grouped_prompt(
        date_str=date_str,
        hour=hour,
        event_count=len(events),
        noise_count=noise_count,
        hourly_stats=hourly_stats,
        cumulative=cumulative,
        top_apps=top_apps,
        git_commits=git_commits,
        browser_visits=browser_visits,
        top_browser=top_browser,
        important_notifications=important_notifications,
        notification_stats=notification_stats,
        consumption_confirmed=consumption_confirmed,
        prev_blocks=prev_blocks,
        events=events,
    )

    try:
        result = await call_llm_json(
            prompt,
            system=HOURLY_SYSTEM_PROMPT,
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
        hourly=hourly_stats,                                # Phase 3: Python computed
        cumulative=cumulative,                              # Phase 3: Python computed
        narrative=result.get("narrative", ""),
        top_apps=top_apps,
        git_commits=git_commits,                            # Phase 3: Python extracted
        important_notifications=important_notifications,     # Phase 2: Python graded
        browser_visits=browser_visits,                       # Phase 3: Python extracted
        consumption_items=consumption_confirmed,              # Phase 1: Python extracted
        patterns=result.get("patterns", []),
        raw_stats=raw_stats,                                    # with sleep/total_spent overrides above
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
