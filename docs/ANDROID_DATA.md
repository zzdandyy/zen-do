# Android 数据采集技术方案

## 概述

Android 端从纯事件查看器升级为数据采集终端，覆盖设备状态、传感器、定位、通知、应用使用、通话短信、蓝牙、NFC、语音 9 大类共 27 种事件类型。

所有事件通过 WebSocket 实时上传服务端，本地 Room 数据库作离线队列。

---

## 1. 采集架构

```
┌─────────────────────────────────────────────────────┐
│                   Foreground Service                 │
│              (状态栏常驻 "Zendo 正在监测")             │
│                                                     │
│  ┌──────────┐ ┌──────────┐ ┌──────────────┐        │
│  │ Broadcast │ │  Sensor  │ │  Location    │        │
│  │ Receiver  │ │ Listener │ │  Listener    │        │
│  │ (系统广播) │ │ (步数/AR)│ │  (GPS定位)   │        │
│  └──────────┘ └──────────┘ └──────────────┘        │
│                                                     │
│  ┌──────────────┐ ┌────────────────────┐            │
│  │ Notification │ │  Accessibility     │            │
│  │ Listener     │ │  Service           │            │
│  │ (通知内容)    │ │  (无障碍事件)       │            │
│  └──────────────┘ └────────────────────┘            │
│                                                     │
│  ┌──────────┐ ┌──────────┐ ┌──────────┐            │
│  │ Telephony│ │  Usage   │ │ Bluetooth│            │
│  │ (通话/短信)│ │  Stats   │ │ / NFC    │            │
│  └──────────┘ └──────────┘ └──────────┘            │
│                                                     │
│  ┌──────────────────────────┐                       │
│  │    EventBus / Channel    │                       │
│  │    (统一事件管道)          │                       │
│  └──────────┬───────────────┘                       │
│             ▼                                       │
│  ┌──────────────────────┐                           │
│  │  WsClient + Room DB  │──▶ Server                │
│  └──────────────────────┘                           │
└─────────────────────────────────────────────────────┘
```

- **EventCollector** 接口统一所有采集源：`suspend fun collect(): Event?`
- 各采集器通过 Kotlin `Channel<Event>` 汇总到 `EventPipeline`
- Pipeline 做去重 + 本地写 Room + WebSocket 发送
- 前台服务持有 WakeLock 防止 CPU 休眠丢失事件

---

## 2. 事件类型目录

### 2.1 设备状态（无需权限，BroadcastReceiver）

| event_type | 触发时机 | 频率 |
|-----------|---------|------|
| `android.device.boot` | 开机完成 | 极少 |
| `android.device.shutdown` | 关机 | 极少 |
| `android.device.lock` | 锁屏 | 日常 |
| `android.device.unlock` | 解锁 | 日常 |
| `android.device.screen_on` | 亮屏 | 日常 |
| `android.device.screen_off` | 息屏 | 日常 |
| `android.device.battery` | 电量变化 ≥5% | 定期 |
| `android.device.power_connected` | 接入充电 | 日常 |
| `android.device.power_disconnected` | 断开充电 | 日常 |

**`android.device.battery` raw_data:**
```json
{
  "level": 0.75,
  "charging": true,
  "charger_type": "usb",
  "temperature_celsius": 32.0,
  "health": "good"
}
```

**`android.device.boot` / `android.device.shutdown` raw_data:**
```json
{
  "boot_time_ms": 1718234567890
}
```

**其他设备事件 raw_data:**
```json
{}
```

**采集方式：** `BroadcastReceiver` 注册 `ACTION_BOOT_COMPLETED`、`ACTION_SHUTDOWN`、`ACTION_USER_PRESENT`、`ACTION_SCREEN_ON/OFF`、`ACTION_BATTERY_CHANGED`、`ACTION_POWER_CONNECTED/DISCONNECTED`。

---

### 2.2 网络连接（无需权限，BroadcastReceiver）

| event_type | 触发时机 |
|-----------|---------|
| `android.network.wifi_connected` | WiFi 连接 |
| `android.network.wifi_disconnected` | WiFi 断开 |
| `android.network.bluetooth_connected` | 蓝牙设备连接 |
| `android.network.bluetooth_disconnected` | 蓝牙设备断开 |
| `android.network.headphone_plug` | 耳机插入 |
| `android.network.headphone_unplug` | 耳机拔出 |

**raw_data:**
```json
{
  "ssid": "Office-5G",
  "bssid": "aa:bb:cc:dd:ee:ff"
}
```
```json
{
  "device_name": "AirPods Pro",
  "device_type": "headset",
  "device_mac": "aa:bb:cc:dd:ee:ff"
}
```
```json
{
  "type": "headset",
  "has_mic": true
}
```

**采集方式：** `BroadcastReceiver` 注册 `WifiManager.WIFI_STATE_CHANGED_ACTION`、`BluetoothDevice.ACTION_ACL_CONNECTED/DISCONNECTED`、`Intent.ACTION_HEADSET_PLUG`。

---

### 2.3 传感器（ACTIVITY_RECOGNITION 权限）

| event_type | 采样频率 | 说明 |
|-----------|---------|------|
| `android.sensor.steps` | 每 10 分钟 | 累计步数（从开机算） |
| `android.sensor.activity` | 实时回调 | Google Play Services 活动识别 |

**`android.sensor.steps` raw_data:**
```json
{
  "cumulative_steps": 8432,
  "since_boot_ms": 36000000,
  "source": "counter_sensor"
}
```

**`android.sensor.activity` raw_data:**
```json
{
  "type": "walking",
  "confidence": 92,
  "duration_since_last_s": 45
}
```

**活动类型枚举：** `still` | `walking` | `running` | `cycling` | `in_vehicle` | `tilting` | `unknown`

**采集方式：**
- 步数：`SensorManager.registerListener(Sensor.TYPE_STEP_COUNTER)` — 不用持续唤醒，读取累计值即可，设 10 分钟定时采集
- 活动识别：Google Play Services `ActivityRecognitionClient` 实时回调，去重后上报

---

### 2.4 定位（ACCESS_FINE_LOCATION + 前台服务）

| event_type | 触发条件 | 频率 |
|-----------|---------|------|
| `android.location.position` | GPS 定位 | 移动中 2min，静止 10min |
| `android.location.geofence` | 进出常驻地 | 事件触发 |

**`android.location.position` raw_data:**
```json
{
  "lat": 22.5431,
  "lng": 114.0579,
  "accuracy_m": 12.0,
  "altitude_m": 45.2,
  "speed_mps": 1.2,
  "bearing": 270.0,
  "provider": "gps",
  "is_moving": true
}
```

**`android.location.geofence` raw_data:**
```json
{
  "transition": "enter",
  "geofence_id": "home",
  "geofence_name": "家",
  "lat": 22.5431,
  "lng": 114.0579,
  "radius_m": 200
}
```

**采集方式：**
- `FusedLocationProviderClient.requestLocationUpdates()` 设 `Priority.PRIORITY_HIGH_ACCURACY`
- 用 `ActivityRecognition` 的活动类型 + 加速度计方差判断是否移动，动态调整 `setInterval(120000)` / `setInterval(600000)`
- Geofence 从用户常驻地自动学习（前两周手动标注家/公司，之后 AI 自动聚类），用 `GeofencingClient` 注册

---

### 2.5 应用使用（PACKAGE_USAGE_STATS + QUERY_ALL_PACKAGES）

| event_type | 触发时机 |
|-----------|---------|
| `android.usage.foreground` | 应用进入前台或切换 App |

**raw_data:**
```json
{
  "package_name": "com.tencent.mm",
  "app_name": "微信",
  "category": "social",
  "previous_package": "com.twitter.android",
  "previous_duration_s": 342
}
```

**说明：** 只上报一条事件，包含当前 App 和上一个 App 的停留时长（在切前台时计算）。不额外做定期轮询。

**采集方式：** `UsageStatsManager.queryUsageStats()` 每 30 秒轮询当前前台 App，检测到变化时触发。`QUERY_ALL_PACKAGES` 用于解析包名到应用名 + 类别。

---

### 2.6 通知（NotificationListenerService，用户手动授权）

| event_type | 触发时机 |
|-----------|---------|
| `android.notification.posted` | 任何 App 发出通知（含取消） |

**raw_data:**
```json
{
  "package_name": "com.eg.android.AlipayGphone",
  "app_name": "支付宝",
  "category": "payment",
  "title": "到账通知",
  "text": "您的账户收到转账 35.00 元",
  "summary": "到账 35.00 元",
  "ticker": "到账通知",
  "is_ongoing": false,
  "is_clearable": true,
  "channel_id": "transaction",
  "when_ms": 1718234567890,
  "actions": ["查看详情", "忽略"]
}
```

**说明：**
- `title` + `text` + `ticker` 保留完整的原始文本，不做手机端结构化
- `category` 是 Android 系统分类（alarm/call/email/error/event/message/navigation/progress/promo/recommendation/reminder/service/social/status/system/transport）
- `actions` 是通知上可点的按钮文字（如"查看详情"、"标记已读"）
- 通知移除时上报 `android.notification.removed`（raw 仅含 `package_name` + `key`）

**采集方式：** 继承 `NotificationListenerService`，重写 `onNotificationPosted()` / `onNotificationRemoved()`。

---

### 2.7 无障碍事件（AccessibilityService，用户手动授权）

| event_type | 触发时机 |
|-----------|---------|
| `android.accessibility.event` | App 内窗口变化、内容变化、按钮点击等 |

**raw_data:**
```json
{
  "package_name": "com.tencent.mm",
  "app_name": "微信",
  "class_name": "com.tencent.mm.ui.chatting.ChattingUI",
  "event_type": "TYPE_VIEW_TEXT_CHANGED",
  "text": "好的，明天见",
  "content_description": "",
  "is_clickable": false,
  "is_focused": true,
  "window_title": "聊天窗口 - 张三",
  "time_ms": 1718234567890
}
```

**过滤策略（必须）：**
- 只采集 `TYPE_VIEW_CLICKED`、`TYPE_VIEW_TEXT_CHANGED`、`TYPE_WINDOW_STATE_CHANGED`、`TYPE_WINDOW_CONTENT_CHANGED` 四种事件类型
- 文本超过 500 字截断
- 密码类型输入框跳过
- 同 package + class_name + text 的重复事件 1 秒内去重

**采集方式：** 继承 `AccessibilityService`，重写 `onAccessibilityEvent()`。

---

### 2.8 通话记录（READ_CALL_LOG + READ_PHONE_STATE）

| event_type | 触发时机 |
|-----------|---------|
| `android.telephony.call` | 来电/去电/未接 |

**raw_data:**
```json
{
  "type": "incoming",
  "number": "13800138000",
  "contact_name": "张三",
  "duration_s": 124,
  "ring_start_ms": 1718234500000,
  "answer_time_ms": 1718234512000,
  "end_time_ms": 1718234636000,
  "is_contact": true
}
```

**`type` 枚举：** `incoming` | `outgoing` | `missed` | `rejected`

**采集方式：**
- `TelephonyManager` + `PhoneStateListener` 监听通话状态变化
- 通话结束后查询 `CallLog.Calls` 拿精确时长和号码
- 联系人姓名从 `ContactsContract` 查询（仅已存联系人）

---

### 2.9 短信（READ_SMS + SEND_SMS）

| event_type | 触发时机 |
|-----------|---------|
| `android.telephony.sms` | 收/发短信 |

**raw_data:**
```json
{
  "type": "received",
  "address": "106901234567",
  "contact_name": "招商银行",
  "body": "您尾号1234的信用卡本期账单金额 3,500.00 元，到期还款日 7月15日。",
  "date_ms": 1718234567000,
  "is_contact": true
}
```

**`type` 枚举：** `received` | `sent`

**采集方式：** `ContentObserver` 监听 `content://sms` URI 变化。

---

### 2.10 语音 + 文字指令（主动输入通道）

语音和文字是 Zendo 的**主动输入通道** —— 用户在手机上说话或打字，服务端 AI 解析出待办、消费、命令、笔记。命令自动中转到桌面端执行。**两种输入方式共用同一套 AI 解析管道。**

**流程：**
```
语音：按住悬浮球 → 录音 → 松开上传 → 服务端 ASR 转写 →
文字：点按悬浮球 → 输入框 → 回车发送                 →
                                                      ↓
                                            parse_voice(文本)
                                                      ↓
  ├─ TODO    → ai.parsed 事件（存入 DB）
  ├─ 消费    → ai.parsed 事件（存入 DB）
  ├─ 命令    → ai.parsed 事件 + hub.relay_to_desktop()
  └─ 笔记    → ai.parsed 事件（存入 DB）
```

#### 语音输入

| event_type | 触发时机 |
|-----------|---------|
| `mobile.voice` | 用户结束录音，音频文件上传完成 |

**raw_data:**
```json
{
  "duration_s": 12.5,
  "format": "aac",
  "file_size_bytes": 100352,
  "sample_rate_hz": 16000,
  "audio_url": "https://server/zendo/audio/2026-06-15/abc123.aac"
}
```

**交互：** 按住悬浮球→录音（球变红+脉动+计时）→松开结束→上传音频→球恢复蓝色。

**采集方式：** `MediaRecorder` → AAC-LC 16kHz 单声道 → WebSocket 二进制帧上传 → 发送 `mobile.voice` JSON 事件。服务端先跑 ASR 转写，再走 `parse_voice()`。

#### 文字输入

| event_type | 触发时机 |
|-----------|---------|
| `mobile.text` | 用户在输入框回车发送 |

**raw_data:**
```json
{
  "text": "明天上午十点重构大疆上传模块，下午喝了杯星巴克",
  "char_count": 27
}
```

**交互：** 点按悬浮球（非长按）→ 底部弹出输入框 + 键盘 → 输入文字 → 回车发送 → 输入框收起。长按 = 语音，短按 = 文字。

**服务端处理：** 收到 `mobile.text` 后直接调用 `parse_voice(text)` —— 文字不需要转写，跳过 ASR 步骤直接进 AI 解析。处理链与语音完全一致。

**服务端需新增：** 在 `server/main.py` 的 WS 消息循环中增加对 `mobile.text` 事件的处理，调用 `_handle_voice(user_id, event_id, text)` —— 函数名叫 voice 但传什么文本都能解析。

**与桌面端语音的关系：** 手机端是主要语音入口（随时随地），桌面端如需要后续加。

---

### 2.11 蓝牙扫描（BLUETOOTH_SCAN + BLUETOOTH_CONNECT + 前台服务）

| event_type | 频率 |
|-----------|------|
| `android.bluetooth.scan` | 每 10 分钟扫描一次（30 秒窗口），结果去重后上报 |

**raw_data:**
```json
{
  "scan_start_ms": 1718234500000,
  "scan_duration_ms": 30000,
  "devices": [
    {
      "name": "AirPods Pro",
      "address": "AA:BB:CC:DD:EE:FF",
      "type": "ble",
      "rssi": -62,
      "tx_power": 4,
      "device_class": 2360324,
      "uuids": ["0000110a-0000-1000-8000-00805f9b34fb"]
    }
  ],
  "device_count": 5
}
```

**采集方式：** `BluetoothLeScanner.startScan()` 无过滤（拿所有设备），30 秒后自动停止。每次扫描结果按 `address` 去重（保留最强 RSSI）。

---

### 2.12 NFC（NFC + NFC_TRANSACTION，仅主动触碰）

| event_type | 触发时机 |
|-----------|---------|
| `android.nfc.tag` | 手机触碰 NFC 标签 |

**raw_data:**
```json
{
  "tag_id": "04A2B3C4D5E6F708",
  "technology": "IsoDep",
  "tech_list": ["IsoDep", "NfcA", "Ndef"],
  "is_ndef": true,
  "ndef_records": [
    {
      "tnf": 1,
      "type": "U",
      "payload_hex": "687474703a2f2f6578616d706c652e636f6d"
    }
  ],
  "atqa": "0004",
  "sak": 8,
  "timestamp_ms": 1718234567890
}
```

**说明：** NFC 是被动采集——只有用户主动拿手机靠近标签才会触发。Android 会对 NFC payload 做最大程度解析（NDEF 记录、卡类型等）。

**采集方式：** 前台 Activity 注册 `PendingIntent` 走 Android Tag Dispatch System。读卡模式除非 Root，否则只能读到公开数据。

---

## 3. 权限清单

| 权限 | 级别 | 用户操作 | 对应事件 |
|------|------|---------|---------|
| INTERNET | Normal | 安装时自动 | 全部 |
| RECORD_AUDIO | Dangerous | 运行时弹窗 | voice.record |
| ACCESS_FINE_LOCATION | Dangerous | 运行时弹窗 | location.* |
| ACTIVITY_RECOGNITION | Dangerous | 运行时弹窗 | sensor.steps, sensor.activity |
| BLUETOOTH_SCAN | Dangerous | 运行时弹窗 | bluetooth.scan |
| BLUETOOTH_CONNECT | Dangerous | 运行时弹窗 | bluetooth.* |
| READ_CALL_LOG | Dangerous | 运行时弹窗 | telephony.call |
| READ_SMS | Dangerous | 运行时弹窗 | telephony.sms |
| QUERY_ALL_PACKAGES | Signature | 安装时自动 | usage.* |
| PACKAGE_USAGE_STATS | Signature | 系统设置手动授权 | usage.* |
| POST_NOTIFICATIONS | Dangerous | 运行时弹窗 | 前台服务通知 |
| FOREGROUND_SERVICE | Normal | 安装时自动 | 架构 |
| FOREGROUND_SERVICE_LOCATION | Normal | 安装时自动 | location.* |
| FOREGROUND_SERVICE_DATA_SYNC | Normal | 安装时自动 | 架构 |
| **系统设置手动开启（无权限弹窗）：** ||||
| NotificationListener | - | 系统设置页面手动授权 | notification.* |
| AccessibilityService | - | 系统设置页面手动授权 | accessibility.* |

---

## 4. 前台服务设计

```
状态栏通知内容：
  "Zendo 正在监测"
  副标题："正在采集 XX 项数据" + 当前事件数
  不可划掉 (setOngoing=true)
  低优先级 (PRIORITY_LOW) 无声音提示
```

**Service 生命周期：**
- `onCreate()` → 初始化所有 Collector + EventPipeline + Room + WsClient
- `onStartCommand()` → 启动所有采集器 + acquire partial WakeLock
- `onDestroy()` → 停止所有采集器 + release WakeLock + flush 离线队列 + 关闭 WS
- 通过 `START_STICKY` 保持存活（系统杀后自动重启）

---

## 5. 离线队列

与桌面端 Agent 相同策略：
- 所有事件先写 Room `events` 表（与接收服务端事件的表共用）
- `WsClient` 发送成功标记 `sent=1`，失败则保留 `sent=0`
- 连接恢复后按 timestamp ASC 批量补发未发送事件
- 超过 7 天未发送的事件自动丢弃
- 事件 ID 使用 `UUID.randomUUID().toString()` 在客户端生成

---

## 6. 数据量估算

按每日使用估算：

| 事件类型 | 日均条数 | 单条大小 |
|---------|---------|---------|
| device.* | ~80 | ~100B |
| network.* | ~20 | ~150B |
| sensor.steps | 144 (10min) | ~100B |
| sensor.activity | ~200 | ~120B |
| location.position | ~360 (移动 2h) | ~200B |
| usage.foreground | ~150 | ~200B |
| notification.posted | ~200 | ~500B |
| accessibility.event | ~500 | ~400B |
| telephony.* | ~10 | ~300B |
| bluetooth.scan | 144 (10min) | ~500B |
| voice.record | ~5 | ~100KB (音频文件) |
| text.input | ~3 | ~150B |
| nfc.tag | ~5 | ~300B |

**每日数据量约 1-2MB（含音频），不含音频约 500KB。**

---

## 7. 实现优先级

| 阶段 | 内容 | 依赖 |
|------|------|------|
| **P0** | 前台服务 + EventPipeline + 离线队列 | 架构基石 |
| **P1** | 设备状态（lock/battery/screen） + 步数 + 网络连接 | BroadcastReceiver + Sensor |
| **P2** | 定位 + 活动识别 | Location + AR |
| **P3** | 通知 + 应用使用 | NotificationListener + UsageStats |
| **P4** | 通话 + 短信 | CallLog + SMS ContentObserver |
| **P5** | 蓝牙扫描 + NFC + 语音录制 | BLE + NFC + AudioRecord |
| **P6** | 无障碍事件 | AccessibilityService（最后做，副作用大） |

P0-P5 可以一次性写完（大部分是独立采集器），P6 无障碍需要单独处理因为 Android 对无障碍服务的审查比较严格。
