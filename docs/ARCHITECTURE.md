# Zendo 技术方案

## 一、系统拓扑

```
┌──────────────────────────────────────────────────────────────────┐
│                         Cloud Server                             │
│  ┌──────────┐  ┌──────────┐  ┌──────────┐  ┌───────────────┐   │
│  │ WS Hub   │  │ AI Queue │  │ SQLite   │  │ FCM Pusher    │   │
│  │ (relay)  │  │ (worker) │  │ (store)  │  │ (notify)      │   │
│  └────┬─────┘  └──────────┘  └──────────┘  └───────────────┘   │
│       │                                                          │
└───────┼──────────────────────────────────────────────────────────┘
        │  WSS (TLS WebSocket)
        │  single persistent connection per device
        │
   ┌────┴──────────────────────┐
   │                           │
   ▼                           ▼
┌──────────────┐        ┌──────────────┐
│ Android App  │        │ Desktop Agent│
│              │        │              │
│ • Timeline   │        │ • Git hooks  │
│ • Voice input│        │ • Shell hooks│
│ • Summary    │        │ • File watch │
│              │        │ • Cmd exec   │
│              │        │ • Tray icon  │
│              │        │              │
│              │        │   ┌────────┐ │
│              │        │   │Browser │ │
│              │        │   │Ext (JS)│─┤
│              │        │   └────────┘ │
└──────────────┘        └──────────────┘
```

**关键设计决策：服务器只做中转和 AI，不做业务逻辑。智能在两端，服务器是 dumb pipe + smart brain。**

---

## 二、通信协议

### 2.1 传输层

WebSocket over TLS，单连接复用。双向 JSON 帧。

```
Phone  ←────────── WSS ──────────→ Server ←──── WSS ────→ Desktop
```

一个设备一条连接，用 `device_id` 标识。Server 维护一个连接池，按 `user_id` 路由。

### 2.2 消息信封

```json
{
  "msg_id": "uuid",
  "msg_type": "event | command | ack | heartbeat",
  "sender": "mobile | desktop | server",
  "timestamp": "ISO8601",
  "payload": { ... }
}
```

### 2.3 消息类型

**event** — 设备上报事件

```json
{
  "msg_type": "event",
  "sender": "desktop",
  "payload": {
    "event_type": "git.commit",
    "event_id": "uuid",
    "timestamp": "ISO8601",
    "raw": {
      "repo": "/home/user/project",
      "branch": "main",
      "message": "fix upload callback",
      "files_changed": 3,
      "insertions": 27,
      "deletions": 5
    }
  }
}
```

**command** — 手机发指令到电脑，或 AI 解析出的命令

```json
{
  "msg_type": "command",
  "sender": "mobile",
  "payload": {
    "command_id": "uuid",
    "action": "restart_service",
    "target": "dev-server",
    "source": "voice",   
    "confirm_required": false
  }
}
```

**command_result** — 电脑执行结果回传

```json
{
  "msg_type": "command_result",
  "sender": "desktop",
  "payload": {
    "command_id": "uuid",
    "success": true,
    "output": "Service restarted in 2.3s",
    "exit_code": 0
  }
}
```

**ack** — 服务器确认消息已存储/转发

```json
{
  "msg_type": "ack",
  "sender": "server",
  "payload": {
    "ack_msg_id": "uuid",
    "stored": true
  }
}
```

### 2.4 离线策略

两端各自维护本地 SQLite 缓存队列（发送失败的消息积压在本地）。重连后依次重放，FIFO 保序。

手机端和电脑端用同一套逻辑：

```
发消息 → 写入本地缓存 → 发送 → 收到 ack → 删除本地缓存
                                  ↘ 失败 → 等待重连 → 批量重放
```

---

## 三、事件模型

### 3.1 事件是核心数据单元

所有数据都以事件形式存在，不做业务建模。事件的本质是"某个时间点发生了一件事"。

```sql
CREATE TABLE events (
    id              TEXT PRIMARY KEY,          -- UUID
    user_id         TEXT NOT NULL,             -- 单用户场景可固定
    timestamp       TEXT NOT NULL,             -- ISO8601
    source          TEXT NOT NULL,             -- mobile | desktop | browser | ai
    event_type      TEXT NOT NULL,             -- 见 3.2
    raw_data        TEXT NOT NULL,             -- JSON, 原始数据
    parsed_data     TEXT,                      -- JSON, AI 解析结果, 可为 NULL
    related_events  TEXT,                      -- JSON array of event IDs, 可为 NULL
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX idx_events_user_time ON events(user_id, timestamp DESC);
CREATE INDEX idx_events_type ON events(user_id, event_type);
```

### 3.2 事件类型枚举

```
mobile.sensor.step          — 步数变化
mobile.sensor.wifi          — WiFi 切换
mobile.sensor.charge        — 充电/拔电
mobile.sensor.screen        — 屏幕亮灭
mobile.sensor.location      — geofence 进出
mobile.sensor.nfc           — NFC 触碰标签
mobile.sensor.bluetooth     — 蓝牙设备进出范围
mobile.sensor.activity      — 活动状态 (走路/静止/车上)

mobile.voice                — 语音输入（原始转写文本）
mobile.text                 — 文字输入

mobile.usage.app            — App 使用记录
mobile.usage.notification   — 通知摘要

desktop.git.commit          — Git 提交
desktop.git.branch          — 切分支
desktop.shell.command       — 终端命令
desktop.file.edit           — 文件编辑
desktop.system.lock         — 锁屏
desktop.system.unlock       — 解锁
desktop.system.sleep        — 休眠
desktop.system.wake         — 唤醒
desktop.system.window       — 活跃窗口切换

desktop.browser.visit       — 网页访问
desktop.browser.idle        — 浏览器空闲

desktop.command.result      — 电脑执行命令的结果

ai.parsed                   — AI 对某个事件的解析结果
ai.summary.hourly           — 每小时小节
ai.summary.daily            — 日终总结
ai.insight                  — 交叉分析洞察
```

### 3.3 事件关联

`related_events` 字段是 JSON 数组，存储关联的其他事件 ID。关联由 AI 完成。

例如手机 NFC 碰工位标签:

```
event_id = "evt-001", type = "mobile.sensor.nfc"
event_id = "evt-002", type = "desktop.system.unlock"
event_id = "evt-003", type = "desktop.shell.command", raw = "docker-compose up"
    → AI 将 evt-001, evt-002, evt-003 互相关联
    → evt-003.related_events = ["evt-001", "evt-002"]
```

事件关联的目标：当用户看时间线上某一条事件时，能看到它在上下文中的前后因果。

---

## 四、手机端架构

### 4.1 技术栈

| 层 | 选型 |
|---|------|
| 语言 | Kotlin |
| 最低 SDK | Android 8 (API 26) |
| UI | Jetpack Compose |
| 网络 | OkHttp WebSocket |
| 本地缓存 | Room (SQLite) |
| 推送 | Firebase Cloud Messaging |
| 语音转写 | Android `SpeechRecognizer` (离线模型) 或服务端 ASR API |

### 4.2 模块结构

```
app/
├── ui/
│   ├── TimelineScreen        — 时间线主页
│   ├── SummaryScreen          — 日终总结
│   └── VoiceOverlay           — 语音悬浮球 + 录音界面
├── collector/
│   ├── StepCollector          — 定时快照步数
│   ├── BatteryCollector       — 充电/电量广播
│   ├── ScreenCollector        — 屏幕亮灭广播
│   ├── WifiCollector          — WiFi 变化广播
│   ├── UsageStatsCollector    — App 使用历史拉取
│   ├── NotificationCollector  — NotificationListenerService
│   └── ActivityCollector      — Activity Recognition API
├── network/
│   ├── WsClient               — WebSocket 连接管理
│   ├── WsMessage              — 消息序列化
│   └── OfflineCache           — 本地缓存 + 重放
├── sync/
│   └── EventSync              — 从服务器拉取电脑端事件
├── voice/
│   ├── VoiceRecorder          — 录音
│   └── VoiceSender            — 上传音频片段
└── push/
    └── FcmService             — 接收推送（日终总结通知等）
```

### 4.3 采集策略

**大部分采集不需要后台常驻——广播接收器 + 打开 App 时拉取历史即可。**

```
步数采集:
  方式: JobScheduler 每 15 分钟读一次 STEP_COUNTER
  长驻: 否，系统调度

WiFi 切换:
  方式: BroadcastReceiver (android.net.wifi.STATE_CHANGE)
  长驻: 否，系统唤醒

充电/拔电:
  方式: BroadcastReceiver (ACTION_POWER_CONNECTED / DISCONNECTED)
  长驻: 否

屏幕亮灭:
  方式: BroadcastReceiver (ACTION_SCREEN_ON / OFF)
  长驻: 否

App 使用历史:
  方式: 打开 App 时 UsageStatsManager.queryUsageStats() 拉取过去时间段
  长驻: 否

通知内容:
  方式: NotificationListenerService
  长驻: 是（系统管理生命周期，授权后自动维持）

Activity Recognition:
  方式: ActivityRecognitionClient.requestActivityUpdates()
  长驻: 系统回调，不需要自己保活

Geofence:
  方式: GeofencingClient
  长驻: 系统回调，不需要自己保活

蓝牙设备:
  方式: BluetoothLeScanner.startScan() + 前台 Service
  长驻: 是（仅此一项需要前台 Service，用于实时距离检测）
```

### 4.4 悬浮球

```kotlin
// SYSTEM_ALERT_WINDOW 权限, WindowManager 添加一个 overlay View
// 长按触发录音，抬起结束
// 录音期间显示波形 + 计时器
// 松手后上传音频 → 服务端转写 + AI 解析
```

悬浮球不是 Service，就是一个 View 挂在 WindowManager 上。用户关掉权限则回退到通知栏入口。

### 4.5 时间线渲染逻辑

时间线不是本地数据库直出，而是**手机本地事件 + 从服务器同步的电脑事件 + AI 事件 → 按时间戳合流 → Compose LazyColumn 渲染**。

每种 event_type 对应一个 Composable 卡片组件。卡片的数据来源是 `raw_data` + `parsed_data` 两个 JSON 字段。

---

## 五、电脑端架构

### 5.1 技术栈

| 层 | 选型 |
|---|------|
| 语言 | Python 3.11+ |
| 运行方式 | 安装脚本创建 venv，`pip install zendo-agent` 或直接 `python -m zendo_agent` |
| GUI | 系统托盘 (pystray) + 本地 Web UI (localhost 打开浏览器) |
| 网络 | websockets (Python) |
| 文件监视 | watchdog |
| 本地缓存 | aiosqlite |
| HTTP 服务 | aiohttp (localhost:19199) |
| 打包 | PyInstaller (可选, 单文件分发) |

### 5.2 进程结构

```
agentd (单进程, asyncio event loop)

├── ws_client           — WebSocket 到服务器，收发消息
├── ws_offline_cache    — 本地 SQLite 缓存 (aiosqlite)，断网积压
├── http_server         — aiohttp, localhost:19199, 收浏览器插件 + Shell Hook 事件
│   ├── POST /event     —   接收本地事件
│   └── GET /ping       —   健康检查
├── collector/
│   ├── git_watcher     —   扫描仓库 + 安装 .git/hooks 脚本
│   ├── shell_watcher   —   zsh preexec/precmd → HTTP 到 Agent
│   ├── file_watcher    —   watchdog 监听项目目录
│   └── system_watcher  —   锁屏/解锁/休眠/唤醒 (dbus/IOKit)
├── executor/
│   └── command_runner  —   接收指令, 倒计时 toast, 执行 subprocess
├── notifier/
│   ├── tray_icon       —   pystray 系统托盘 + 右键菜单
│   └── toast           —   命令倒计时弹窗 (tkinter / osascript)
└── setup/
    └── installer       —   一键安装 Git Hook + Shell Hook
```

### 5.3 Git Hook 采集

Agent 的安装脚本 `agentd setup` 找到用户的所有 Git 仓库（递归扫描 `~/` 下 `.git`），在每个 `.git/hooks/` 下创建软链或脚本：

```bash
#!/bin/bash
# .git/hooks/post-commit

REPO=$(git rev-parse --show-toplevel)
BRANCH=$(git rev-parse --abbrev-ref HEAD)
MESSAGE=$(git log -1 --format=%B HEAD)
FILES_CHANGED=$(git diff-tree --no-commit-id --numstat -r HEAD | wc -l)

curl -s -X POST http://localhost:19199/event \
  -H "Content-Type: application/json" \
  -d "{
    \"event_type\": \"desktop.git.commit\",
    \"raw\": {
      \"repo\": \"$REPO\",
      \"branch\": \"$BRANCH\",
      \"message\": \"$MESSAGE\",
      \"files_changed\": $FILES_CHANGED
    }
  }" &
```

同样方式处理 `post-checkout`（切分支）、`post-merge`（合并）。

### 5.4 Shell Hook 采集

安装脚本在 `~/.zshrc` 末尾追加：

```bash
# Zendo shell hook
__zendo_preexec() {
    echo "{\"cmd\":\"$(echo "$1" | sed 's/"/\\"/g')\",\"cwd\":\"$PWD\",\"ts\":\"$(date -u +%Y-%m-%dT%H:%M:%SZ)\"}" \
        | curl -s -X POST http://localhost:19199/event -H "Content-Type: application/json" -d @- &
}
preexec_functions+=(__zendo_preexec)
```

每次用户敲命令就会发一条 HTTP 到 Agent。`precmd` 同样方式钩子拿返回码和执行时长。

### 5.5 文件编辑监听

Agent 内部用 `watchdog` 监听用户配置的项目目录。watchdog 能拿到文件变更事件（created / modified / deleted）。去重（1 秒内同一文件的多次 modified 合并为一条），每分钟汇总一批推给服务器，不做逐条推送。

```json
{
  "event_type": "desktop.file.edit",
  "raw": {
    "files": [
      {"path": "src/upload/handler.ts", "edits": 12, "duration_seconds": 340},
      {"path": "src/upload/test.ts", "edits": 5, "duration_seconds": 120}
    ],
    "period_start": "...",
    "period_end": "..."
  }
}
```

### 5.6 系统事件

跨平台方案：

| 平台 | 锁屏/解锁 | 休眠/唤醒 |
|------|----------|----------|
| Linux | `logind` D-Bus signal (dbus-python) | 同上 |
| macOS | Quartz `CGDisplay` API via pyobjc 或 `osascript -e '...'` 轮询 | IOKit power state via pyobjc |

Linux 上监听 D-Bus 可以直接起一个 asyncio 子进程跑 `gdbus monitor`，或者用 dbus-python 在 executor 线程里监听。macOS 上用 pyobjc 调 Quartz 的 `CGDisplayRegisterReconfigurationCallback`，或者用 `osascript` 查询 `CGSSessionScreenIsLocked`。

### 5.7 命令执行流程

```
Server                             Desktop Agent
   │                                     │
   │ ──── command_msg ──────────────→    │
   │                                     ├── 检查白名单
   │                                     ├── 写入 toasts 队列
   │                                     ├── 弹出桌面 Toast
   │                                     │   "重启 dev 服务 [5]s ESC取消"
   │                                     ├── 等待 5 秒
   │                                     │   ├── 用户按 ESC → 取消 → 回传 cancelled
   │                                     │   └── 超时 → 执行
   │                                     │
   │ ←──── command_result ────────       │
   │                                     │
```

白名单配在 `~/.config/zendo/config.yaml`：

```yaml
commands:
  - name: restart_dev
    action: "systemctl --user restart dev-server"
    confirm_required: false
    timeout: 5

  - name: deploy_test
    action: "./scripts/deploy-test.sh"
    confirm_required: true
    timeout: 10

  - name: custom
    action: "_allow_custom"
    confirm_required: true
    timeout: 10
```

`_allow_custom` 是用户可以语音发任意命令的模式——服务端的命令白名单只校验 action 名，custom 每次都需确认。

---

## 六、浏览器插件架构

### 6.1 结构

```
zendo-extension/
├── manifest.json
├── background.js        — Service Worker, 页面切换 + 计时
├── content.js           — Content Script (空, 只需要注入)
└── options.html         — 设置页 (可选)
```

### 6.2 数据采集

```javascript
// background.js

let currentTab = null;
let enterTime = null;

chrome.tabs.onActivated.addListener(async (activeInfo) => {
  // 离开旧 tab → 记录停留时长
  if (currentTab) {
    const duration = Date.now() - enterTime;
    if (duration > 2000) {  // 忽略 2 秒内切换
      fetch('http://localhost:19199/event', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          event_type: 'desktop.browser.visit',
          raw: {
            url: currentTab.url,
            title: currentTab.title,
            duration_ms: duration
          }
        })
      });
    }
  }
  // 进入新 tab
  const tab = await chrome.tabs.get(activeInfo.tabId);
  currentTab = tab;
  enterTime = Date.now();
});

// 浏览器空闲 (所有 tab 无活动)
chrome.idle.onStateChanged.addListener((state) => {
  if (state === 'idle' || state === 'locked') {
    fetch('http://localhost:19199/event', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        event_type: 'desktop.browser.idle',
        raw: { state }
      })
    });
  }
});
```

### 6.3 为什么不需要后台

Chrome MV3 的 Service Worker 不持久，但 `chrome.idle.onStateChanged` 和 `tabs.onActivated` 都是事件驱动的——浏览器自己唤醒你的背景脚本，不需要你自己常驻。完美匹配被动的采集模型。

---

## 七、服务器架构

### 7.1 技术栈

| 层 | 选型 |
|---|------|
| 语言 | Python 3.11+ |
| Web 框架 | FastAPI |
| WebSocket | FastAPI built-in WebSocket + asyncio |
| 数据库 | SQLite (WAL mode) + aiosqlite |
| 定时任务 | APScheduler (事件关联、日终总结) |
| AI 调用 | httpx 调 Claude API / OpenAI API |
| ASR | Whisper API (或本地 whisper.cpp) |
| 推送 | Firebase Admin SDK (firebase-admin) |
| 部署 | Docker Compose on VPS |

### 7.1.1 为什么用 SQLite 而不是 MySQL

这个系统是**单用户、低并发、数据量可控**的场景：

- 一天几百条事件，一年约十万条。SQLite 单表千万级以下毫无压力
- WAL 模式下读写不互斥——写事件和读时间线可以同时进行
- 没有独立进程，备份就是 `scp data.db`，迁移就是复制文件
- MySQL 带来的连接池、并发控制、主从复制在这个场景一个都用不上，但运维成本（安装、配置用户权限、开端口、定期维护）一个不少
- SQLite 内置 JSON 函数 (`json_extract`, `json_each`) 能直接在 SQL 里查 `raw_data` 和 `parsed_data` 的字段，比 MySQL 的 JSON 操作更简洁

如果未来要支持多人、Web 端多并发写入，再迁移到 PostgreSQL——但现在考虑这个是过度设计。

### 7.2 服务组件

```
zendo_server/
├── main.py                    — FastAPI 入口 + WebSocket endpoint
├── hub.py                     — WsHub: 连接管理，按 user_id 索引 DevicePair
├── relay.py                   — Relay: 手机↔电脑 消息转发
├── store.py                   — EventStore: SQLite CRUD
├── ai/
│   ├── voice_parser.py        — 语音转写 + LLM 结构化解析
│   ├── event_correlator.py    — 事件关联 (APScheduler 定时)
│   └── summarizer.py          — 小时/日终总结
├── push/
│   └── fcm_pusher.py          — FCM 推送通知
├── config.py                  — YAML 配置加载
└── models.py                  — Pydantic models + 消息类型定义
```

### 7.3 WebSocket Hub

```
Hub
├── connections map[user_id]*DevicePair
│
DevicePair
├── mobile   *WsConn     — 手机连接, nil 表示离线
├── desktop  *WsConn     — 电脑连接, nil 表示离线
└── pending  []Message   — 离线消息队列 (对方不在线时暂存)
```

路由逻辑：

```
收到 mobile 消息 →
  存储到 SQLite
  ├── 如果是 event → ack, 什么都不用转发
  └── 如果是 command → 查 desktop 在线
        ├── 在线 → 转发 + 写入 pending
        └── 离线 → 写入 pending, desktop 上线时重放
        （其实 command 还要走 AI 解析，见 7.5）

收到 desktop 消息 →
  存储到 SQLite
  ├── 如果是 event → ack
  └── 如果是 command_result → 转发给 mobile
```

### 7.4 数据库

SQLite 单文件，WAL 模式，一个用户一个库文件。数据都在用户自己服务器上。

```sql
-- 核心事件表（已定义在第三节）
-- events

-- AI 解析结果独立存储
CREATE TABLE ai_results (
    id              TEXT PRIMARY KEY,
    event_id        TEXT NOT NULL,           -- 关联的原始事件
    result_type     TEXT NOT NULL,           -- todo | consumption | command | note
    data            TEXT NOT NULL,           -- JSON
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (event_id) REFERENCES events(id)
);

-- 日终总结存储
CREATE TABLE daily_summaries (
    id              TEXT PRIMARY KEY,
    date            TEXT NOT NULL,           -- YYYY-MM-DD
    content         TEXT NOT NULL,           -- Markdown
    generated_at    TEXT NOT NULL
);

-- 命令白名单
CREATE TABLE command_whitelist (
    action          TEXT PRIMARY KEY,
    shell_command   TEXT NOT NULL,
    confirm_required INTEGER NOT NULL DEFAULT 0,
    timeout_seconds INTEGER NOT NULL DEFAULT 5
);
```

### 7.5 AI 处理管线

```
                     ┌────────────┐
mobile.voice  ──────→│ ASR (转写)  │
                     └─────┬──────┘
                           │ 转写文本
                     ┌─────▼──────┐
                     │ LLM 解析    │
                     │ prompt:     │
                     │ "从这段话里  │
                     │  提取:      │
                     │  - TODO     │
                     │  - 消费记录  │
                     │  - 命令     │
                     │  - 笔记     │
                     │  输出 JSON" │
                     └─────┬──────┘
                           │ ai_results (多条)
              ┌────────────┼────────────┐
              ▼            ▼            ▼
           TODO 表    消费记录表    命令执行器
              │            │            │
              │            │            ▼
              │            │      Desktop Agent
              └────────────┴────────────┘
                           │
                           ▼
                    所有结果作为
                    ai.parsed 事件
                    写回 events 表
```

**语音解析的关键**：LLM 一次输出多种结构化结果，不轮询、不分步。

Prompt 设计原则（说明设计意图，不是最终 prompt）：

> "不要漏。不要确认。不拆分的就不返回。多条 todo 就返回数组。没有某类结果就返回空数组。"

### 7.6 事件关联

事件关联不实时做。每小时跑一次。

输入：过去 1 小时的混排事件列表（手机 + 电脑 + AI）
输出：`related_events` 字段补全

关联逻辑交给 LLM，输入是这段时间内的事件 JSON 列表，输出是关联关系：

```json
{
  "event_id": "evt-xxx",
  "related_to": ["evt-yyy", "evt-zzz"],
  "relation_type": "causal_temporal"
}
```

### 7.7 日终总结

每日 22:00 定时触发（用户可配）。

输入：当天的全部事件 + AI 解析结果
输出：结构化的日终总结（参见 PRD 6.3）

LLM Prompt 设计意图：
- 按维度分组：工作产出、消费饮食、想法笔记、身体状态
- 标记异常（和前两天不一样的模式）
- 如果数据不足则不硬编——"今天记录较少"

生成后：写 SQLite → 推送 FCM 到手机 → 手机上拉取渲染。

### 7.8 部署

```yaml
# docker-compose.yml
services:
  zendo-server:
    image: zendo-server:latest
    volumes:
      - ./data:/data           # SQLite 文件持久化
      - ./config.yaml:/config.yaml
    ports:
      - "443:443"              # WSS
    environment:
      - ANTHROPIC_API_KEY=xxx
      - FCM_CREDENTIALS=/fcm.json
    restart: unless-stopped
```

---

## 八、安全设计

### 8.1 设备认证

首次启动时设备生成 Ed25519 密钥对，公钥注册到服务器。之后每条消息用私钥签名。Server 验证签名确认设备身份。

```
注册流程:
  Phone → 生成密钥对 → WSS 带公钥连接
  Server → 生成配对码 (6 位数字, 5 分钟有效)
  Desktop → 启动后弹出输入框 → 输入配对码 → 发送公钥
  Server → 验证配对码 → 绑定两个公钥到同一 user_id
```

### 8.2 命令安全（已覆蓋在 5.7）

- 白名单 action
- 不可逆操作需二次确认
- 桌面倒计时取消

### 8.3 数据安全

- Server 和两端之间全程 WSS（TLS）
- SQLite 文件属于用户，在自己的 VPS 上
- 不做任何第三方数据上报
- AI API 调用只发文本事件内容，不带任何身份信息

---

## 九、系统事件流总览

```
09:05  Phone NFC 碰标签
       │→ mobile.sensor.nfc ──→ Server: store + ack
       │                       (Desktop 此时还是锁屏状态)
       │
09:06  Phone 发 command: wake_screen
       │→ Server: 查 desktop 在线 → 转发
       │→ Desktop: 收到 → macOS caffeinate 唤醒屏幕
       │→ Desktop: system.wake 事件 → Server
09:08  Desktop: Shell hook 捕获 "git checkout -b feature/x"
       │→ desktop.shell.command → Server
09:10  Desktop: Shell hook 捕获 "docker-compose up"
       │→ desktop.shell.command → Server
09:15-12:00
       Desktop: 持续产生 git.commit, file.edit, shell.command 事件
       │→ 每分钟批量发送 → Server
       │
13:45  Phone: 语音 "大疆接口要重构，第二杯咖啡，重启 dev"
       │→ mobile.voice → Server
       │→ ASR 转写
       │→ LLM 解析 → ai.parsed 事件
       │    ├── TODO: "重构大疆接口" → tasks 表
       │    ├── 消费: 咖啡 × 1 → consumption 表
       │    └── command: restart_dev → 转发 Desktop → 执行 → command_result
       │
14:00  Server: EventCorrelator 小时任务
       │→ 关联 09:05-14:00 的所有事件
       │→ 更新 related_events 字段
       │
22:00  Server: Summarizer 日终
       │→ 输入当天全部事件
       │→ LLM 生成总结
       │→ FCM push → Phone notification
       │
22:01  Phone: 用户点开通知
       │→ SummaryScreen 拉取 daily_summaries
       │→ 渲染结构化总结
```

---

## 十、开发路线

### Phase 1：通信 + 基础事件

- Server: WebSocket Hub + SQLite store
- Android: WsClient + 时间线 UI（硬编码 mock 数据）
- Desktop: Agent 骨架 + WsClient + Tray icon
- 验证: 手机发一条文本事件 → Server 存储 → 手机时间线刷新看到

### Phase 2：电脑端采集

- Git hooks 安装脚本 + HTTP 接收
- Shell hooks 安装
- File watcher（fsnotify）
- System event watcher
- 验证: 开发一天 → Server 数据库看到各种事件类型

### Phase 3：手机端采集 + 语音输入

- 广播接收器采集（WiFi/电量/屏幕/步数）
- 悬浮球 + 录音 + ASR
- LLM 语音解析管线
- 命令执行链路（手机语音 → 电脑执行）

### Phase 4：AI 总结

- 事件关联（小时级）
- 日终总结生成
- FCM 推送
- SummaryScreen UI

### Phase 5：浏览器 + 全量感知

- Chrome/Firefox 插件
- Activity Recognition
- NotificationListener
- Geofence
- 蓝牙/NFC

---

*文档版本：v0.1 | 2026-06-12 | 完整架构版*
