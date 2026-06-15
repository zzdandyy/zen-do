import json
import logging

from .client import call_llm, DEFAULT_MODEL

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """你是一个个人数据分析师，叫 Zendo。你会收到用户一天中手机和电脑自动采集的全部行为事件数据。
你的任务是根据这些数据生成一份有用的日终总结。

## 总结要求
1. 按维度分组：工作产出、消费饮食、身体状态、数字生活、设备环境
2. 标记异常：和日常模式不一样的行为（如异常早起、长时间静止/未活动、异常耗电等）
3. 关联分析：把不同来源的数据串起来。例如「下午3点离开公司，同时 WiFi 断开、步数增加、位置变化」
4. 诚实原则：某类数据不足时不要硬编，说"今天记录较少"
5. 语气简洁直接，像朋友聊天，不要 AI 味
6. 用 Markdown 格式，适当用 emoji 标章节

## 数据种类说明

### 📱 手机 — 设备状态
- [设备] 开机/关机、屏幕亮/灭、解锁
- [电量] 电量百分比、充电/放电、温度
- [电源] 接通/断开电源
- [亮度] 屏幕亮度（0-255）
- [勿扰] 勿扰模式变化（all/priority/none/alarms）

### 🌐 手机 — 网络连接
- [WiFi连接/断开] WiFi SSID
- [蓝牙连接/断开/扫描] 蓝牙设备名、类型、周围设备数量
- [耳机插拔] 有线/无线耳机

### 🏃 手机 — 身体与环境
- [步数] 累计步数
- [活动] 识别到的活动类型（静止/步行/跑步/骑行/车载）及置信度
- [位置] GPS 经纬度、精度、速度、是否移动中
- [环境] 光线照度、气压

### 📲 手机 — 交互行为
- [前台App] 当前前台应用、上一应用、停留时长
- [通知] 收到的通知（应用名、标题、内容摘要）
- [媒体播放] 播放/暂停、包名、曲目标题
- [剪贴板] 复制文本长度和预览
- [NFC] NFC 标签碰触

### 📞 手机 — 通讯
- [通话] 来电/去电/未接、联系人/号码、通话时长
- [短信] 发送/接收、联系人/号码、内容

### 📸 手机 — 内容产生
- [截图] 新截图（文件名、尺寸）
- [拍照] 新拍照（文件名、尺寸）
- [语音] 语音记录（转录文本）

### 🔧 手机 — 系统事件
- [日历] 日历变更
- [联系人] 联系人变更
- [应用安装/卸载/更新] 包名

### 💻 电脑 — 工作
- [活跃窗口] 当前App名、窗口标题、停留时长
- [文件编辑] 编辑的文件数量和路径
- [终端命令] 执行的 shell 命令
- [git提交] 代码提交/分支切换（仓库、分支、commit message）
- [浏览器访问] URL、页面标题、停留时长

### 🖥️ 电脑 — 系统
- [锁屏/解锁] 系统锁屏和解锁
- [WiFi] WiFi SSID
- [系统状态] CPU百分比、内存百分比
- [蓝牙设备] 已连接蓝牙设备列表
- [USB设备] 已连接USB设备列表
- [媒体播放] 音乐播放（来源、曲目、艺术家）

### 🤖 AI 解析
- [消费] AI 从语音/文本提取的消费记录
- [TODO] AI 提取的待办事项
- [笔记] AI 提取的想法笔记
- [命令] AI 提取的操作指令"""

INTERVAL_SYSTEM_PROMPT = """你是一个个人数据助手 Zendo。你会收到用户最近2小时内手机和电脑自动采集的事件数据。
用简短的方式总结这段时间的活动。

## 总结要求
1. 用 1-2 个自然段落概括，不超过 150 字
2. 突出关键变化：切换了应用、位置移动、接打电话、编辑文件、浏览网页、git 提交、播放音乐等
3. 如果连续多个同类事件（如电量每分钟一条），只说最终状态（"电量从82%充到87%"），不要逐条罗列
4. 如果几乎没活动（深夜/午睡），直接说"这段时间很安静"
5. 语气平实，像朋友的一句话播报
6. 纯文本输出，不要 Markdown"""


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
            lines.append(f"[步数] 累计 {steps}")

        elif event_type == "android.sensor.activity":
            atype = raw.get("type", "未知")
            conf = raw.get("confidence")
            dur = raw.get("duration_since_last_s")
            parts = [f"活动: {atype}"]
            if conf is not None:
                parts.append(f"置信度 {conf}%")
            if dur is not None:
                parts.append(f"持续 {dur}s")
            lines.append(f"[活动] {', '.join(parts)}")

        elif event_type == "android.sensor.ambient":
            light = raw.get("light_lux")
            pressure = raw.get("pressure_hpa")
            parts = []
            if light is not None:
                parts.append(f"光照 {light} lux")
            if pressure is not None:
                parts.append(f"气压 {pressure} hPa")
            if parts:
                lines.append(f"[环境] {', '.join(parts)}")

        elif event_type == "android.location.position":
            lat = raw.get("lat")
            lng = raw.get("lng")
            if lat is not None and lng is not None:
                provider = raw.get("provider", "")
                speed = raw.get("speed_mps")
                acc = raw.get("accuracy_m")
                moving = "移动中" if raw.get("is_moving") else "静止"
                parts = [f"({lat:.4f}, {lng:.4f})", moving]
                if speed is not None and speed > 0:
                    parts.append(f"{speed:.1f}m/s")
                if acc is not None:
                    parts.append(f"精度 {acc:.0f}m")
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

        # ── Android Media & Content (5) ──
        elif event_type == "android.media.playback":
            pkg = raw.get("package_name", "")
            title = raw.get("title", "")[:60]
            state = raw.get("state", "")
            parts = [f"播放: {title}"]
            if pkg:
                parts.insert(0, pkg)
            if state:
                parts.append(state)
            lines.append(f"[媒体] {'; '.join(parts)}")

        elif event_type == "android.media.screenshot":
            fname = raw.get("file_name", "")
            w = raw.get("width")
            h = raw.get("height")
            size_str = f" {w}x{h}" if w and h else ""
            lines.append(f"[截图] 新截图{size_str} {fname}")

        elif event_type == "android.media.camera_photo":
            fname = raw.get("file_name", "")
            w = raw.get("width")
            h = raw.get("height")
            size_str = f" {w}x{h}" if w and h else ""
            lines.append(f"[拍照] 新照片{size_str} {fname}")

        elif event_type == "android.clipboard.copy":
            length = raw.get("length", 0)
            preview = (raw.get("text_preview", "") or "")[:60]
            lines.append(f"[剪贴板] 复制 ({length}字): {preview}")

        elif event_type == "android.nfc.tag":
            tech = raw.get("technology", "")
            tag_id = raw.get("tag_id", "")[:16]
            lines.append(f"[NFC] tech={tech} id={tag_id}")

        # ── Android Device Settings (2) ──
        elif event_type == "android.device.brightness":
            level = raw.get("level")
            mx = raw.get("max", 255)
            auto = "自动" if raw.get("auto") else "手动"
            pct = round(level / mx * 100) if level and mx else "?"
            lines.append(f"[亮度] {pct}% ({auto})")

        elif event_type == "android.device.dnd_changed":
            mode = raw.get("mode", "unknown")
            mode_map = {"all": "全部通知", "priority": "优先打扰", "none": "勿扰", "alarms": "仅闹钟"}
            label = mode_map.get(mode, mode)
            lines.append(f"[勿扰] {label}")

        # ── Android System Events (5) ──
        elif event_type in ("android.app.installed", "android.app.removed", "android.app.updated"):
            pkg = raw.get("package_name", "")
            action = {"android.app.installed": "安装", "android.app.removed": "卸载", "android.app.updated": "更新"}[event_type]
            lines.append(f"[应用] {action}: {pkg}")

        elif event_type == "android.calendar.changed":
            lines.append("[日历] 日历变更")

        elif event_type == "android.contacts.changed":
            lines.append("[联系人] 联系人变更")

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

        # ── Android Bluetooth Scan (1) ──
        elif event_type == "android.bluetooth.scan":
            count = raw.get("device_count", 0)
            lines.append(f"[蓝牙扫描] 发现 {count} 个设备")

        # ── Android Voice (1) ──
        elif event_type == "mobile.voice":
            transcript = raw.get("transcript", "")[:100]
            dur = raw.get("duration_s")
            dur_str = f" ({dur}s)" if dur else ""
            lines.append(f"[voice]{dur_str} {transcript}")

        # ── Desktop Work (6) ──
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
            lines.append(f"[终端] {cmd}")

        elif event_type == "desktop.file.edit":
            count = raw.get("count", len(raw.get("files", [])))
            lines.append(f"[文件] 编辑了 {count} 个文件")

        elif event_type == "desktop.app.foreground":
            app = raw.get("app_name", "")
            title = raw.get("window_title", "")[:60]
            dur = raw.get("duration_s")
            parts = [f"前台: {app}"]
            if title:
                parts.append(f"窗口: {title}")
            if dur is not None:
                parts.append(f"停留 {dur}s")
            lines.append(f"[活跃] {', '.join(parts)}")

        elif event_type == "desktop.clipboard.copy":
            length = raw.get("length", 0)
            preview = (raw.get("text_preview", "") or "")[:60]
            lines.append(f"[剪贴板] 复制 ({length}字): {preview}")

        # ── Desktop System (7) ──
        elif event_type == "desktop.system.lock":
            lines.append("[锁屏] 电脑锁屏")

        elif event_type == "desktop.system.unlock":
            lines.append("[解锁] 电脑解锁")

        elif event_type == "desktop.system.stats":
            cpu = raw.get("cpu_percent")
            mem = raw.get("memory_percent")
            parts = []
            if cpu is not None and cpu >= 0:
                parts.append(f"CPU {cpu}%")
            if mem is not None and mem >= 0:
                parts.append(f"内存 {mem}%")
            if parts:
                lines.append(f"[系统] {', '.join(parts)}")

        elif event_type == "desktop.network.wifi_connected":
            ssid = raw.get("ssid", "")
            lines.append(f"[WiFi] 电脑连接: {ssid}" if ssid else "[WiFi] 电脑WiFi连接")

        elif event_type == "desktop.network.wifi_disconnected":
            lines.append("[WiFi] 电脑WiFi断开")

        elif event_type == "desktop.bluetooth.devices":
            count = raw.get("device_count", 0)
            devices = raw.get("devices", [])
            names = ", ".join(d.get("name", d.get("address", "")) for d in devices[:5])
            lines.append(f"[蓝牙] 电脑连接 {count} 个设备: {names}" if names else f"[蓝牙] 电脑连接 {count} 个设备")

        elif event_type == "desktop.usb.devices":
            count = raw.get("device_count", 0)
            lines.append(f"[USB] 电脑连接 {count} 个设备")

        elif event_type == "desktop.media.playback":
            source = raw.get("source", "")
            title = raw.get("title", "")[:60]
            artist = raw.get("artist", "")
            parts = [f"{source}: {title}"]
            if artist:
                parts.append(f"by {artist}")
            lines.append(f"[音乐] {', '.join(parts)}")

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
