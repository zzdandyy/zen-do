import json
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
- [设备]: 开机/关机、屏幕亮灭、解锁、电量、电源连接
- [网络]: WiFi/蓝牙连接断开、耳机插拔
- [传感器]: 步数、活动类型、位置
- [使用]: 前台 app 切换
- [通知]: 收到的通知
- [通话]/[短信]: 电话和短信
- [浏览器]: 网页访问
- [git]: 代码提交/分支切换
- [shell]: 终端命令
- [files]: 文件编辑
- [voice]: 语音记录
- [消费]/[TODO]/[笔记]/[命令]: AI 解析的结构化数据"""

INTERVAL_SYSTEM_PROMPT = """你是一个个人数据助手。你会收到用户最近2小时内自动采集的行为事件数据，
你的任务是用简短的方式总结这段时间的活动。

总结要求：
1. 用 1-2 个自然段落概括这2小时的活动，不超过 150 字
2. 突出关键变化：切换了 app、位置移动、接打电话、浏览了什么网站等
3. 如果这段时间几乎没有活动（如深夜），直接说"这段时间很安静，没有明显活动"
4. 语气简洁平实，像朋友间的一句话播报
5. 用纯文本输出，不要 Markdown 格式"""


def _format_events_for_prompt(events: list[dict]) -> str:
    """Format a list of event dicts into a compact string for the LLM."""
    lines = []
    for e in events:
        event_type = e.get("event_type", "unknown")
        raw = e.get("raw_data", "{}")
        if isinstance(raw, str):
            raw = json.loads(raw)

        # ── Android Device State (8) ──
        if event_type == "android.device.boot":
            boot_ms = raw.get("boot_time_ms", "")
            lines.append(f"[设备] 开机 boot_time={boot_ms}ms")

        elif event_type == "android.device.shutdown":
            lines.append("[设备] 关机")

        elif event_type == "android.device.screen_on":
            lines.append("[设备] 屏幕亮起")

        elif event_type == "android.device.screen_off":
            lines.append("[设备] 屏幕关闭")

        elif event_type == "android.device.unlock":
            lines.append("[设备] 解锁")

        elif event_type == "android.device.battery":
            level = raw.get("level", "?")
            charging = "充电中" if raw.get("charging") else "放电中"
            temp = raw.get("temperature_celsius")
            temp_str = f" {temp}°C" if temp is not None else ""
            lines.append(f"[设备] 电量 {level}% {charging}{temp_str}")

        elif event_type == "android.device.power_connected":
            lines.append("[设备] 接通电源")

        elif event_type == "android.device.power_disconnected":
            lines.append("[设备] 断开电源")

        # ── Android Network (6) ──
        elif event_type == "android.network.wifi_connected":
            ssid = raw.get("ssid", "")
            lines.append(f"[网络] WiFi 连接: {ssid}" if ssid else "[网络] WiFi 连接")

        elif event_type == "android.network.wifi_disconnected":
            lines.append("[网络] WiFi 断开")

        elif event_type == "android.network.bluetooth_connected":
            dev = raw.get("device_name", "") or raw.get("device_type", "设备")
            lines.append(f"[网络] 蓝牙连接: {dev}")

        elif event_type == "android.network.bluetooth_disconnected":
            dev = raw.get("device_name", "设备")
            lines.append(f"[网络] 蓝牙断开: {dev}")

        elif event_type == "android.network.headphone_plug":
            htype = raw.get("type", "耳机")
            lines.append(f"[网络] 耳机插入: {htype}")

        elif event_type == "android.network.headphone_unplug":
            htype = raw.get("type", "耳机")
            lines.append(f"[网络] 耳机拔出: {htype}")

        # ── Android Sensors & Location (3) ──
        elif event_type == "android.sensor.steps":
            steps = raw.get("cumulative_steps", "?")
            lines.append(f"[传感器] 步数累计: {steps}")

        elif event_type == "android.sensor.activity":
            atype = raw.get("type", "未知")
            conf = raw.get("confidence")
            dur = raw.get("duration_since_last_s")
            parts = [f"活动: {atype}"]
            if conf is not None:
                parts.append(f"置信度 {conf}%")
            if dur is not None:
                parts.append(f"距上次 {dur}s")
            lines.append(f"[传感器] {', '.join(parts)}")

        elif event_type == "android.location.position":
            lat = raw.get("lat")
            lng = raw.get("lng")
            if lat is not None and lng is not None:
                provider = raw.get("provider", "")
                speed = raw.get("speed_mps")
                moving = "移动中" if raw.get("is_moving") else "静止"
                parts = [f"({lat:.4f}, {lng:.4f})", moving]
                if speed is not None and speed > 0:
                    parts.append(f"{speed:.1f}m/s")
                if provider:
                    parts.append(provider)
                lines.append(f"[位置] {', '.join(parts)}")
            else:
                lines.append("[位置] 位置更新")

        # ── Android Usage & Apps (3) ──
        elif event_type == "android.usage.foreground":
            app = raw.get("app_name", "") or raw.get("package_name", "")
            cat = raw.get("category", "")
            prev_dur = raw.get("previous_duration_s")
            parts = [f"前台: {app}"]
            if cat:
                parts.append(f"类别: {cat}")
            if prev_dur is not None:
                parts.append(f"上一app使用 {prev_dur}s")
            lines.append(f"[使用] {', '.join(parts)}")

        elif event_type == "android.notification.posted":
            app = raw.get("app_name", "") or raw.get("package_name", "")
            title = (raw.get("title", "") or raw.get("ticker", "") or "")[:60]
            text = (raw.get("text", "") or "")[:40]
            if title:
                lines.append(f"[通知] {app}: {title}")
            elif text:
                lines.append(f"[通知] {app}: {text}")
            else:
                lines.append(f"[通知] {app}")

        elif event_type == "android.notification.removed":
            pkg = raw.get("package_name", "")
            lines.append(f"[通知] 移除: {pkg}")

        # ── Android Communication (2) ──
        elif event_type == "android.telephony.call":
            ctype = raw.get("type", "call")
            contact = raw.get("contact_name", "") or raw.get("number", "未知")
            dur = raw.get("duration_s")
            dur_str = f" {dur}s" if dur else ""
            lines.append(f"[通话] {ctype} {contact}{dur_str}")

        elif event_type == "android.telephony.sms":
            stype = raw.get("type", "sms")
            addr = raw.get("address", "") or raw.get("contact_name", "")
            body = (raw.get("body", "") or "")[:60]
            lines.append(f"[短信] {stype} {addr}: {body}")

        # ── Android Proximity (2) ──
        elif event_type == "android.bluetooth.scan":
            count = raw.get("device_count", 0)
            lines.append(f"[蓝牙扫描] 发现 {count} 个设备")

        elif event_type == "android.nfc.tag":
            tech = raw.get("technology", "")
            tag_id = raw.get("tag_id", "")[:16]
            lines.append(f"[NFC] tech={tech} id={tag_id}")

        # ── Android Voice (1) ──
        elif event_type == "mobile.voice":
            transcript = raw.get("transcript", "")[:100]
            dur = raw.get("duration_s")
            dur_str = f" ({dur}s)" if dur else ""
            lines.append(f"[voice]{dur_str} {transcript}")

        # ── Desktop (6) ──
        elif event_type == "desktop.git.commit":
            msg = raw.get("message", "")
            repo = raw.get("repo", "").split("/")[-1] if raw.get("repo") else ""
            lines.append(f"[git] {repo}: {msg}")

        elif event_type == "desktop.git.branch":
            msg = raw.get("message", "")
            repo = raw.get("repo", "").split("/")[-1] if raw.get("repo") else ""
            branch = raw.get("branch", "")
            lines.append(f"[git] {repo}: branch {branch} - {msg}")

        elif event_type == "desktop.shell.command":
            cmd = raw.get("cmd", "")
            lines.append(f"[shell] {cmd}")

        elif event_type == "desktop.file.edit":
            count = raw.get("count", len(raw.get("files", [])))
            lines.append(f"[files] 编辑了 {count} 个文件")

        elif event_type == "desktop.system.lock":
            lines.append("[system] 锁屏")

        elif event_type == "desktop.system.unlock":
            lines.append("[system] 解锁")

        # ── Browser Extension (2) ──
        elif event_type == "desktop.browser.visit":
            url = raw.get("url", "")[:80]
            title = raw.get("title", "")[:50]
            dur_ms = raw.get("duration_ms")
            dur_str = f" 停留 {dur_ms / 1000:.0f}s" if dur_ms else ""
            lines.append(f"[浏览器] {title or url}{dur_str}")

        elif event_type == "desktop.browser.idle":
            state = raw.get("state", "")
            state_map = {"active": "恢复活跃", "idle": "进入空闲", "locked": "锁屏"}
            label = state_map.get(state, state)
            lines.append(f"[浏览器] {label}")

        # ── Server-generated (2) — skip summary events to avoid recursion ──
        elif event_type in ("ai.summary.daily", "ai.summary.interval"):
            pass

        # ── AI Parsed (1) ──
        elif event_type == "ai.parsed":
            t = raw.get("result_type", "")
            d = raw.get("data", {})
            if t == "consumption":
                item = d.get("item", "")
                amount = d.get("amount")
                cat = d.get("category", "other")
                parts = [f"消费: {item}"]
                if amount is not None:
                    parts.append(f"¥{amount}")
                if cat:
                    parts.append(f"类别: {cat}")
                lines.append(f"[消费] {', '.join(parts)}")
            elif t == "todo":
                title = d.get("title", "")
                note = d.get("note", "")
                deadline = d.get("deadline")
                parts = [f"TODO: {title}"]
                if note:
                    parts.append(f"备注: {note}")
                if deadline:
                    parts.append(f"截止: {deadline}")
                lines.append(f"[TODO] {'; '.join(parts)}")
            elif t == "note":
                content = d.get("content", "")[:80]
                lines.append(f"[笔记] {content}")
            elif t == "command":
                action = d.get("action", "")
                target = d.get("target", "")
                lines.append(f"[命令] {action} -> {target}")

        # ── Catch-all for unknown types ──
        else:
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


async def generate_interval_summary(events: list[dict]) -> str:
    """Generate a brief 2-hour interval summary."""
    if not events:
        return "这2小时没有任何记录。"

    events_text = _format_events_for_prompt(events)
    prompt = f"以下是最近2小时的事件数据（{len(events)} 条）：\n\n{events_text}\n\n请生成本时段的简短总结。"

    summary = await call_llm(prompt, INTERVAL_SYSTEM_PROMPT, model=DEFAULT_MODEL, max_tokens=512)
    logger.info(f"Interval summary generated ({len(summary)} chars)")
    return summary
