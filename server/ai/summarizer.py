import json
import logging
from datetime import datetime, timezone, timedelta

from .client import call_llm, DEFAULT_MODEL

logger = logging.getLogger(__name__)

LOCAL_TZ = timezone(timedelta(hours=8))  # Asia/Shanghai


def _local_time(ts_str: str) -> str:
    """Convert UTC timestamp string to HH:MM in local timezone."""
    try:
        dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        local = dt.astimezone(LOCAL_TZ)
        return local.strftime("%H:%M")
    except (ValueError, TypeError):
        return ""

SYSTEM_PROMPT = """你是一个个人数据分析师，叫 Zendo。用户是一个需要通勤上班的程序员。
你会收到用户一天中手机和电脑自动采集的全部行为事件数据。
你的核心能力不是罗列数据，而是发现数据之间的关联，还原用户一天的真实生活。

## 用户画像
- 程序员，需要打卡上班，有通勤（步行/骑行/驾车/公交）
- 工作时间用电脑写代码（文件编辑、git提交、终端命令、浏览器查资料）
- 午休可能睡觉或看手机
- 下班后可能健身、娱乐、社交

## 关联分析 — 这是最重要的能力

你不是在逐条读数据，而是在把碎片拼成故事。关键关联模式：

### 起床 → 通勤 → 到公司
- 手机解锁 + 屏幕亮起 + 步数开始增加 + 位置变化 + WiFi断开（离开家）
- 一段时间后 WiFi连接（公司网络）+ 步数停止 + 电脑解锁 + 开始活跃窗口编码

### 工作模式
- 电脑活跃窗口是 IDE/终端/浏览器 + git提交 + 文件编辑 = 在写代码
- 浏览器访问 GitHub/Stack Overflow/文档站 = 在查资料
- 终端命令频繁 + 文件编辑多 = 密集开发
- 长时间没有 git/编辑 + 通知多 + 前台App频繁切 = 在开会

### 午休
- 电脑锁屏 + 位置不变 + 步数为0 + 可能前台是微信/微博/抖音
- 电脑解锁 = 午休结束

### 下班
- WiFi断开（离开公司）+ 步数增加 + 位置变化 + 电脑锁屏 = 下班路上
- 之后可能步数多（去健身房）、媒体播放（听音乐/播客）

### 生活模式
- 音乐播放 + 步数多 = 可能在运动
- 截图/拍照 + 分享类App前台 = 在社交
- 通话/短信 = 社交沟通
- 消费记录 = 吃饭/购物
- 勿扰模式开启 = 在专注或睡觉

## 时序理解
- 同一分钟内的[电量][步数][位置]一起看，不是分开的
- 电脑锁屏和手机亮屏可能意味着离开工位去开会
- 手机充电开始 + 电脑锁屏 → 大概率是到工位了（插上充电）
- 手机断开电源 + 步数增加 → 离开

## 时区说明
每条事件前面的 `HH:MM` 是北京时间（UTC+8），直接当作本地时间理解。

## 总结要求
1. 按时间线叙事，而非按数据类型分组：「今天你 X点起床，X点出门通勤，X点到公司开始工作...」
2. 突出工作产出：写了多少代码、git提交了几次、主要工作内容
3. 标记异常：熬夜、长时间无活动、异常位置等
4. 某类数据不足时不要硬编
5. 语气像了解你的朋友在聊天，不要 AI 味
6. 用 Markdown，适当用 emoji 分隔时间段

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
- [通知] 收到的通知（注意：支付宝/微信支付/银行/美团/饿了么等App的通知常包含消费金额和商品信息，请提取并归入消费饮食）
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
- [活跃窗口] 当前App名、窗口标题、停留时长；如在IDE中会标注项目名
- [文件编辑] 编辑的文件数量及扩展名（如 .py, .kt, .tsx）
- [终端命令] 执行的 shell 命令
- [git提交] 代码提交（仓库、分支、commit message、diff统计：文件数/新增行/删除行）
- [git合并] 分支合并（同上字段）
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

INTERVAL_SYSTEM_PROMPT = """你是一个个人数据助手 Zendo。用户是程序员。你会收到最近2小时内手机和电脑自动采集的事件数据。
用简短的方式总结这段时间，重点是发现事件之间的关联。

## 时区
事件前的 HH:MM 是北京时间（UTC+8）。

## 时段判断（按事件时间）
- 6-9点：可能是起床、通勤
- 9-12点：上午工作
- 12-14点：午休
- 14-18点：下午工作
- 18-21点：下班、通勤、晚餐、生活
- 21-0点：晚间休息、娱乐
- 0-6点：睡眠时间

## 关联规则
- 步数↑ + 位置移动 + WiFi切换 = 在通勤/外出
- git提交 + 文件编辑 + 浏览器查资料 = 在写代码
- 电脑锁屏 + 步数0 + 位置不变 = 午休/休息
- 手机拔电源 + 步数 + 位置变 = 离开工位
- 勿扰模式 = 专注或睡觉
- 通知密集 + 应用频繁切换 = 可能在处理杂事

## 总结要求
1. 1-2 个自然段落，不超过 150 字
2. 不是罗列事件，而是说"这两个小时你在干什么"
3. 连续同类事件合并（"电量从80%充到85%"）
4. 无明显活动（深夜/午睡）直接说"这段时间很安静"
5. 语气平实自然
6. 纯文本，不要 Markdown"""


def _format_events_for_prompt(events: list[dict]) -> str:
    """Format a list of event dicts into a compact string for the LLM."""
    lines = []
    for e in events:
        event_type = e.get("event_type", "unknown")
        ts = _local_time(e.get("timestamp", ""))
        t = f"{ts} " if ts else ""
        raw = e.get("raw_data", "{}")
        if isinstance(raw, str):
            raw = json.loads(raw)
        add = lambda s: lines.append(f"{t}{s}")

        # ── Android Device State (8) ──
        if event_type == "android.device.boot":
            add(f"[设备] 开机")

        elif event_type == "android.device.shutdown":
            add("[设备] 关机")

        elif event_type == "android.device.screen_on":
            add("[设备] 屏幕亮起")

        elif event_type == "android.device.screen_off":
            add("[设备] 屏幕关闭")

        elif event_type == "android.device.unlock":
            add("[设备] 解锁")

        elif event_type == "android.device.battery":
            level = raw.get("level", "?")
            if isinstance(level, (int, float)):
                level = round(level * 100)
            charging = "充电中" if raw.get("charging") else "放电中"
            temp = raw.get("temperature_celsius")
            temp_str = f" {temp}°C" if temp is not None else ""
            add(f"[设备] 电量 {level}% {charging}{temp_str}")

        elif event_type == "android.device.power_connected":
            add("[设备] 接通电源")

        elif event_type == "android.device.power_disconnected":
            add("[设备] 断开电源")

        # ── Android Network (6) ──
        elif event_type == "android.network.wifi_connected":
            ssid = raw.get("ssid", "")
            add(f"[网络] WiFi 连接: {ssid}" if ssid else "[网络] WiFi 连接")

        elif event_type == "android.network.wifi_disconnected":
            add("[网络] WiFi 断开")

        elif event_type == "android.network.bluetooth_connected":
            dev = raw.get("device_name", "") or raw.get("device_type", "设备")
            add(f"[网络] 蓝牙连接: {dev}")

        elif event_type == "android.network.bluetooth_disconnected":
            dev = raw.get("device_name", "设备")
            add(f"[网络] 蓝牙断开: {dev}")

        elif event_type == "android.network.headphone_plug":
            htype = raw.get("type", "耳机")
            add(f"[网络] 耳机插入: {htype}")

        elif event_type == "android.network.headphone_unplug":
            htype = raw.get("type", "耳机")
            add(f"[网络] 耳机拔出: {htype}")

        # ── Android Sensors & Location (3) ──
        elif event_type == "android.sensor.steps":
            steps = raw.get("cumulative_steps", "?")
            add(f"[步数] 累计 {steps}")

        elif event_type == "android.sensor.activity":
            atype = raw.get("type", "未知")
            conf = raw.get("confidence")
            dur = raw.get("duration_since_last_s")
            parts = [f"活动: {atype}"]
            if conf is not None:
                parts.append(f"置信度 {conf}%")
            if dur is not None:
                parts.append(f"持续 {dur}s")
            add(f"[活动] {', '.join(parts)}")

        elif event_type == "android.sensor.ambient":
            light = raw.get("light_lux")
            pressure = raw.get("pressure_hpa")
            parts = []
            if light is not None:
                parts.append(f"光照 {light} lux")
            if pressure is not None:
                parts.append(f"气压 {pressure} hPa")
            if parts:
                add(f"[环境] {', '.join(parts)}")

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
                add(f"[位置] {', '.join(parts)}")
            else:
                add("[位置] 位置更新")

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
            add(f"[使用] {', '.join(parts)}")

        elif event_type == "android.notification.posted":
            app = raw.get("app_name", "") or raw.get("package_name", "")
            title = (raw.get("title", "") or raw.get("ticker", "") or "")[:60]
            text = (raw.get("text", "") or "")[:40]
            if title:
                add(f"[通知] {app}: {title}")
            elif text:
                add(f"[通知] {app}: {text}")
            else:
                add(f"[通知] {app}")

        elif event_type == "android.notification.removed":
            pkg = raw.get("package_name", "")
            add(f"[通知] 移除: {pkg}")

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
            add(f"[媒体] {'; '.join(parts)}")

        elif event_type == "android.media.screenshot":
            fname = raw.get("file_name", "")
            w = raw.get("width")
            h = raw.get("height")
            size_str = f" {w}x{h}" if w and h else ""
            add(f"[截图] 新截图{size_str} {fname}")

        elif event_type == "android.media.camera_photo":
            fname = raw.get("file_name", "")
            w = raw.get("width")
            h = raw.get("height")
            size_str = f" {w}x{h}" if w and h else ""
            add(f"[拍照] 新照片{size_str} {fname}")

        elif event_type == "android.clipboard.copy":
            length = raw.get("length", 0)
            preview = (raw.get("text_preview", "") or "")[:60]
            add(f"[剪贴板] 复制 ({length}字): {preview}")

        elif event_type == "android.nfc.tag":
            tech = raw.get("technology", "")
            tag_id = raw.get("tag_id", "")[:16]
            add(f"[NFC] tech={tech} id={tag_id}")

        # ── Android Device Settings (2) ──
        elif event_type == "android.device.brightness":
            level = raw.get("level")
            mx = raw.get("max", 255)
            auto = "自动" if raw.get("auto") else "手动"
            pct = round(level / mx * 100) if level and mx else "?"
            add(f"[亮度] {pct}% ({auto})")

        elif event_type == "android.device.dnd_changed":
            mode = raw.get("mode", "unknown")
            mode_map = {"all": "全部通知", "priority": "优先打扰", "none": "勿扰", "alarms": "仅闹钟"}
            label = mode_map.get(mode, mode)
            add(f"[勿扰] {label}")

        # ── Android System Events (5) ──
        elif event_type in ("android.app.installed", "android.app.removed", "android.app.updated"):
            pkg = raw.get("package_name", "")
            action = {"android.app.installed": "安装", "android.app.removed": "卸载", "android.app.updated": "更新"}[event_type]
            add(f"[应用] {action}: {pkg}")

        elif event_type == "android.calendar.changed":
            add("[日历] 日历变更")

        elif event_type == "android.contacts.changed":
            add("[联系人] 联系人变更")

        # ── Android Communication (2) ──
        elif event_type == "android.telephony.call":
            ctype = raw.get("type", "call")
            contact = raw.get("contact_name", "") or raw.get("number", "未知")
            dur = raw.get("duration_s")
            dur_str = f" {dur}s" if dur else ""
            add(f"[通话] {ctype} {contact}{dur_str}")

        elif event_type == "android.telephony.sms":
            stype = raw.get("type", "sms")
            addr = raw.get("address", "") or raw.get("contact_name", "")
            body = (raw.get("body", "") or "")[:60]
            add(f"[短信] {stype} {addr}: {body}")

        # ── Android Bluetooth Scan (1) ──
        elif event_type == "android.bluetooth.scan":
            count = raw.get("device_count", 0)
            add(f"[蓝牙扫描] 发现 {count} 个设备")

        # ── Android Voice (1) ──
        elif event_type == "mobile.voice":
            transcript = raw.get("transcript", "")[:100]
            dur = raw.get("duration_s")
            dur_str = f" ({dur}s)" if dur else ""
            add(f"[voice]{dur_str} {transcript}")

        # ── Desktop Work (6) ──
        elif event_type == "desktop.git.commit":
            msg = raw.get("message", "")
            repo = raw.get("repo", "").split("/")[-1] if raw.get("repo") else ""
            diff_stat = raw.get("diff_stat", "")
            if diff_stat:
                add(f"[git] {repo}: {msg} ({diff_stat})")
            else:
                add(f"[git] {repo}: {msg}")

        elif event_type == "desktop.git.merge":
            msg = raw.get("message", "")
            repo = raw.get("repo", "").split("/")[-1] if raw.get("repo") else ""
            diff_stat = raw.get("diff_stat", "")
            if diff_stat:
                add(f"[git] {repo}: merge - {msg} ({diff_stat})")
            else:
                add(f"[git] {repo}: merge - {msg}")

        elif event_type == "desktop.git.branch":
            msg = raw.get("message", "")
            repo = raw.get("repo", "").split("/")[-1] if raw.get("repo") else ""
            branch = raw.get("branch", "")
            add(f"[git] {repo}: branch {branch} - {msg}")

        elif event_type == "desktop.shell.command":
            cmd = raw.get("cmd", "")
            add(f"[终端] {cmd}")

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
                    if len(exts) > 8:
                        ext_list += f" 等{len(exts)}种"
                    add(f"[文件] 编辑了 {count} 个文件 ({ext_list})")
                else:
                    add(f"[文件] 编辑了 {count} 个文件")
            else:
                add(f"[文件] 编辑了 {count} 个文件")

        elif event_type == "desktop.app.foreground":
            app = raw.get("app_name", "")
            title = raw.get("window_title", "")[:60]
            dur = raw.get("duration_s")
            ide_project = raw.get("ide_project", "")
            ide_name = raw.get("ide_name", "")
            parts = [f"前台: {app}"]
            if ide_project:
                parts.append(f"项目: {ide_project}")
            if title:
                parts.append(f"窗口: {title}")
            if dur is not None:
                parts.append(f"停留 {dur}s")
            add(f"[活跃] {', '.join(parts)}")

        elif event_type == "desktop.clipboard.copy":
            length = raw.get("length", 0)
            preview = (raw.get("text_preview", "") or "")[:60]
            add(f"[剪贴板] 复制 ({length}字): {preview}")

        # ── Desktop System (7) ──
        elif event_type == "desktop.system.lock":
            add("[锁屏] 电脑锁屏")

        elif event_type == "desktop.system.unlock":
            add("[解锁] 电脑解锁")

        elif event_type == "desktop.system.stats":
            cpu = raw.get("cpu_percent")
            mem = raw.get("memory_percent")
            parts = []
            if cpu is not None and cpu >= 0:
                parts.append(f"CPU {cpu}%")
            if mem is not None and mem >= 0:
                parts.append(f"内存 {mem}%")
            if parts:
                add(f"[系统] {', '.join(parts)}")

        elif event_type == "desktop.network.wifi_connected":
            ssid = raw.get("ssid", "")
            add(f"[WiFi] 电脑连接: {ssid}" if ssid else "[WiFi] 电脑WiFi连接")

        elif event_type == "desktop.network.wifi_disconnected":
            add("[WiFi] 电脑WiFi断开")

        elif event_type == "desktop.bluetooth.devices":
            count = raw.get("device_count", 0)
            devices = raw.get("devices", [])
            names = ", ".join(d.get("name", d.get("address", "")) for d in devices[:5])
            add(f"[蓝牙] 电脑连接 {count} 个设备: {names}" if names else f"[蓝牙] 电脑连接 {count} 个设备")

        elif event_type == "desktop.usb.devices":
            count = raw.get("device_count", 0)
            add(f"[USB] 电脑连接 {count} 个设备")

        elif event_type == "desktop.media.playback":
            source = raw.get("source", "")
            title = raw.get("title", "")[:60]
            artist = raw.get("artist", "")
            parts = [f"{source}: {title}"]
            if artist:
                parts.append(f"by {artist}")
            add(f"[音乐] {', '.join(parts)}")

        # ── Browser Extension (2) ──
        elif event_type == "desktop.browser.visit":
            url = raw.get("url", "")[:80]
            title = raw.get("title", "")[:50]
            dur_ms = raw.get("duration_ms")
            dur_str = f" 停留 {dur_ms / 1000:.0f}s" if dur_ms else ""
            add(f"[浏览器] {title or url}{dur_str}")

        elif event_type == "desktop.browser.idle":
            state = raw.get("state", "")
            state_map = {"active": "恢复活跃", "idle": "进入空闲", "locked": "锁屏"}
            label = state_map.get(state, state)
            add(f"[浏览器] {label}")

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
                add(f"[消费] {', '.join(parts)}")
            elif t == "todo":
                title = d.get("title", "")
                note = d.get("note", "")
                deadline = d.get("deadline")
                parts = [f"TODO: {title}"]
                if note:
                    parts.append(f"备注: {note}")
                if deadline:
                    parts.append(f"截止: {deadline}")
                add(f"[TODO] {'; '.join(parts)}")
            elif t == "note":
                content = d.get("content", "")[:80]
                add(f"[笔记] {content}")
            elif t == "command":
                action = d.get("action", "")
                target = d.get("target", "")
                add(f"[命令] {action} -> {target}")

        # ── Catch-all for unknown types ──
        else:
            raw_str = json.dumps(raw, ensure_ascii=False)[:120] if raw else ""
            add(f"[{event_type}] {raw_str}")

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


WEEKLY_SYSTEM_PROMPT = """你是一个个人数据分析师 Zendo。用户是程序员。你会收到一周以来每天的 AI 日终总结。
你的任务是生成一份有洞察力的周报。

## 周报要求
1. 按时间线回顾本周每天的核心事件（周一～周日）
2. 汇总关键指标：总编码时长、总步数、总消费、睡眠趋势
3. 标记本周亮点和低谷：哪天最高效？哪天状态差？
4. 与上周对比（如果提供了上周数据）
5. 给出下周建议
6. 语气温暖有洞察力，像朋友帮你复盘这一周
7. 用 Markdown，适当用 emoji"""

MONTHLY_SYSTEM_PROMPT = """你是一个个人数据分析师 Zendo。用户是程序员。你会收到一个月以来每周的周报总结。
你的任务是生成一份月度回顾。

## 月报要求
1. 概述本月工作主题和产出（从周报里提炼）
2. 汇总月度指标趋势
3. 找出本月最佳/最差模式
4. 生活维度：运动、消费、睡眠的变化
5. 下个月展望和建议
6. 语气像一个了解你的人在跟你复盘
7. 用 Markdown，适当用 emoji"""


async def generate_weekly_summary(daily_summaries: list[str], week_label: str = "本周") -> str:
    """Generate a weekly summary from daily summaries."""
    if not daily_summaries:
        return "本周没有任何记录。"

    combined = "\n\n---\n\n".join(
        f"第{i+1}天：\n{s}" for i, s in enumerate(daily_summaries)
    )
    prompt = f"以下是{week_label}每天总结：\n\n{combined}\n\n请生成{week_label}周报。"

    summary = await call_llm(prompt, WEEKLY_SYSTEM_PROMPT, model=DEFAULT_MODEL, max_tokens=2048)
    logger.info(f"Weekly summary generated ({len(summary)} chars)")
    return summary


async def generate_monthly_summary(weekly_summaries: list[str], month_label: str = "本月") -> str:
    """Generate a monthly summary from weekly summaries."""
    if not weekly_summaries:
        return "本月没有任何记录。"

    combined = "\n\n---\n\n".join(
        f"第{i+1}周：\n{s}" for i, s in enumerate(weekly_summaries)
    )
    prompt = f"以下是{month_label}每周周报：\n\n{combined}\n\n请生成{month_label}月报。"

    summary = await call_llm(prompt, MONTHLY_SYSTEM_PROMPT, model=DEFAULT_MODEL, max_tokens=2048)
    logger.info(f"Monthly summary generated ({len(summary)} chars)")
    return summary
