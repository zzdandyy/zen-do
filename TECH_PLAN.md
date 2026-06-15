# Zendo 技术方案 v2

> 目标：统一数据处理链路，修复 22 个已知问题，重新设计三层统计架构。

---

## 一、架构概览

```
                        ┌─────────────────────┐
                        │    原始事件 (DB)      │
                        │    40+ 事件类型       │
                        └──────────┬──────────┘
                                   │
              ┌────────────────────┼────────────────────┐
              │ 每小时 XX:01 cron                        │
              │                                        │
              ▼                                        │
    ┌─────────────────────┐                            │
    │  Preprocessor        │  噪声过滤                  │
    │  _filter_noise()     │  6 种 + 扩展类型           │
    └──────────┬──────────┘                            │
               │                                       │
               ▼                                       │
    ┌─────────────────────┐                            │
    │  Prompt Builder      │  本小时事件 → 文本         │
    │  + 前 2 小时统计块    │  上下文窗口               │
    └──────────┬──────────┘                            │
               │                                       │
               ▼                                       │
    ┌─────────────────────┐                            │
    │  AI 调用 (FAST)      │  JSON 结构化输出          │
    │  小时统计             │  数字 + 叙述 + 事件列表    │
    └──────────┬──────────┘                            │
               │                                       │
               ▼                                       │
    ┌─────────────────────┐                            │
    │  ai.stats.hourly     │  持久化到 events 表        │
    │  每天 24 条           │                           │
    └──────────┬──────────┘                            │
               │                                       │
               │  00:01 跑完最后一个块后触发            │
               ▼                                       │
    ┌─────────────────────┐                            │
    │  AI 调用 (PRO)       │  JSON {overview,          │
    │  日报                 │   insights, summary}      │
    └──────────┬──────────┘                            │
               │                                       │
               ▼                                       │
    ┌─────────────────────┐                            │
    │  ai.summary.daily     │  持久化                   │
    └──────────┬──────────┘                            │
               │                                       │
               │  每周一 / 每月 1 日                     │
               ▼                                       │
    ┌─────────────────────┐                            │
    │  AI 调用 (PRO)       │  读日报告 → 周报/月报      │
    │  周报 / 月报          │                           │
    └─────────────────────┘                            │
```

**日边界**: 午夜 00:00

**AI 调用次数/天**: 24 次小时（FAST 模型）+ 1 次日报告（PRO 模型）= **25 次**

**不再需要**: `ai.summary.interval`、独立的 overview AI 调用、独立的 insights AI 调用

---

## 二、数据格式设计

### 2.1 ai.stats.hourly

```json
{
  "date": "2026-06-15",
  "hour": 18,
  "window": { "start": "2026-06-15T18:00:00+08:00", "end": "2026-06-15T18:59:59+08:00" },
  "event_count": 87,
  "noise_count": 53,

  "hourly": {
    "steps_delta": 325,
    "coding_minutes": 45,
    "git_commits": 6,
    "notification_count": 12,
    "spent": 0,
    "screen_minutes": 8,
    "rest_minutes": 0
  },

  "cumulative": {
    "steps": 1744,
    "coding_minutes": 180,
    "git_commits": 29,
    "notification_count": 95,
    "total_spent": 22.00,
    "screen_minutes": 183,
    "rest_minutes": 50
  },

  "narrative": "这个小时你在重构 Zendo 的 UI 组件，提交了 6 次代码。中间收到褚世的微信消息，切过去回了几句。18:40 息屏后开始了 50 分钟的晚间休息。",

  "top_apps": [
    { "name": "VS Code", "minutes": 38 },
    { "name": "微信", "minutes": 8 }
  ],

  "git_commits": [
    { "ts": "18:15", "repo": "zendo", "message": "fix: preprocessor reads ide_project", "diff": "+12 -3" },
    { "ts": "18:32", "repo": "zendo", "message": "fix: summary_store rejects old-format events" }
  ],

  "important_notifications": [
    { "ts": "18:33", "app": "时钟", "title": "7:30 下午即将响铃" },
    { "ts": "18:41", "app": "微信支付", "title": "已支付¥22.00" },
    { "ts": "18:45", "app": "微信", "title": "褚世: 那需要的数据量就有点恐怖了" }
  ],

  "patterns": [
    { "type": "nap", "start": "18:40", "end": "19:30", "duration_minutes": 50, "confidence": "high" }
  ],

  "raw_stats": { /* 完整的 compute_stats() 快照，供日报/前端使用 */ }
}
```

### 2.2 ai.summary.daily

```json
{
  "date": "2026-06-15",
  "period": "daily",
  "overview": "2-3 句概述",
  "insights": [{ "type": "work", "level": "praise", "title": "...", "detail": "...", "suggestion": "..." }],
  "summary": "完整的 Markdown 日终总结",
  "stats": { /* compute_stats() 当天完整结果 */ }
}
```

### 2.3 前端 API

| 端点 | 用途 | 数据源 |
|------|------|--------|
| `GET /stats/{user_id}?period=today` | 实时数字面板 | 最新 `ai.stats.hourly` 的 cumulative 字段 |
| `GET /hourly/{user_id}?date=2026-06-15` | 每小时详细 | 所有 `ai.stats.hourly` 块 |
| `GET /summary/{user_id}/daily?date=2026-06-15` | 洞见 + 日报 | `ai.summary.daily` |
| `GET /summary/{user_id}/weekly?date=...` | 周报 | `ai.summary.weekly` |
| `GET /summary/{user_id}/monthly?date=...` | 月报 | `ai.summary.monthly` |

---

## 三、文件变更清单

| 操作 | 文件 | 说明 |
|------|------|------|
| **新增** | `server/ai/hourly.py` | 小时 AI 生成：prompt 构建 + AI 调用 + JSON 输出 |
| **改写** | `server/pipeline.py` | 日报改为读 `ai.stats.hourly`，不再读原始事件 |
| **改写** | `server/preprocessor.py` | 修 bug + 扩展噪声过滤 + 上下文组装 |
| **改写** | `server/stats.py` | 睡眠检测改为滑动窗口 |
| **改写** | `server/main.py` | 新增 hourly cron + hourly API + 日/周/月触发链 |
| **删除** | `server/ai/summarizer.py` | 事件格式化逻辑迁移到 hourly.py |
| **删除** | `server/ai/insights.py` | 由日报 AI 统一生成 |
| **不改** | `server/scheduler.py` | 现有的 every_hour/every_day 已够用 |
| **不改** | `server/store.py` | 复用现有 events 表 |
| **不改** | `server/summary_store.py` | 缓存逻辑不变，格式兼容 |
| **改** | `desktop-agent/web/assets/app.js` | 前端 API 调用调整（见第七节） |
| **改** | `desktop-agent/web/index.html` | 结构微调（如有需要） |

---

## 四、22 条 ISSUE 修复方案

### 🔴 高优先级（链路断裂）

**#16 通知内容在 pipeline 中完全丢失**
- 修复：`hourly.py` 的 prompt builder 从 raw events 中提取重要通知的标题+文本（支付、天气、闹钟、微信消息等），写进 `important_notifications` 字段。日报告 AI 读小时块时自然看到这些内容。
- 关键点：迁移 `summarizer.py::_format_events_for_prompt()` 的通知格式化逻辑。

**#3 `desktop.app.foreground` 无数据**
- 修复：排查 `desktop-agent/activity_monitor.py`。此事件是 coding_minutes 和 work_session 检测的数据源。修复后 coding_minutes 正常 >0。
- 位置：Desktop Agent 端，非后端代码。

**#13 微信支付通知合并导致消费明细丢失**
- 两个方向同时做：
  - 短期：银行通知不受合并影响（招行每条单独发），从银行通知提取消费金额和商户
  - 长期：研究 `NotificationListenerService.getActiveNotifications()` 能否拿到子通知

**#21 Preprocessor 状态泄漏 bug**
- 修复：在 `process()` 开头（Stage 1 之前）调用 `_clear_buckets()`。一行改动。

### 🟡 中优先级（结构优化）

**#17 summarizer.py 635 行死代码**
- 操作：提取 `_format_events_for_prompt()` 的精华（通知格式化、事件→文本映射）迁移到 `hourly.py` 的 prompt builder。确认无引用后删除 `summarizer.py`。

**#18 噪声过滤只覆盖 6 种类型**
- 修复：扩展 `_filter_noise()` 覆盖 `notification.removed`、`browser.idle`、`clipboard.copy`（同内容 5 分钟内合并）、`dnd_changed`（仅 mode 变化时保留）。

**#19 夜间睡眠检测硬编码 0-6 点**
- 修复：`stats.py` 的 `_estimate_sleep()` 改为全天滑动窗口。规则：
  - 连续 > 30 分钟无 `screen_on`/`unlock` + 步数为 0 + 环境光 < 5 lux
  - > 2 小时标记为 sleep，10min-2h 标记为 nap
  - 去掉所有硬编码的时间窗口

**#20 `_extract_significant` 遗漏高价值事件**
- 修复：改为在 `hourly.py` 中构建。包含：重要通知、git 提交、浏览器访问 URL、消费事件。每小时最多 10 条，保留具体文本。

**#15 自动睡眠检测功能**
- 修复：同 #19，滑动窗口检测。输出到 `ai.stats.hourly` 的 `patterns` 字段，日报告 AI 自然看到。

**#7 缺少周/月总结事件**
- 修复：当前 scheduler 已经配了 weekly/monthly 的 cron，但只周一/1 日触发。确保 pipeline 生成的周/月报告正确存储为 `ai.summary.weekly` / `ai.summary.monthly`。手动触发一次验证。

**#6 `ai.summary.interval` 仅有 5 条**
- 操作：`ai.summary.interval` 不再生成。被 `ai.stats.hourly` 取代。旧的 5 条 interval 事件留在 DB 不影响。

**#22 13 种事件类型无数据**
- 其中 `desktop.app.foreground`（#3）、`android.sensor.activity`（#4）、`desktop.shell.command`（#5）已在 ISSUES 中单独追踪。其余低频/硬件事件（NFC、蓝牙、耳机、通话等）可能确实没有触发场景，不是 bug，标记为观察。

### 🟢 低优先级（体验优化）

**#1 步数采样频率过高**
- 修复：Android 端 StepCollector 加本地去重，步数变化 < 50 步不上报。后端 preprocessor 已有 5 分钟桶兜底。

**#2 GPS 位置采集严重不足**
- 修复：排查 Android LocationCollector 触发策略。高频步数时段应同步触发位置采集。

**#4 `android.sensor.activity` 无数据**
- 修复：排查 Android ActivityCollector 的 ActivityRecognition API 权限和回调。

**#5 `desktop.shell.command` 无数据**
- 修复：确认 `make setup-hooks` 是否成功注入 shell hook。

**#10 DND 重复上报** → Android 端，仅在 mode 变化时上报。

**#11 环境光亮屏密集时断档** → Android 端，传感器独立于屏幕状态。

**#12 1 秒亮屏误触** → Android 端，screen_on 3 秒内无 unlock 则不上报。

**#14 闹钟仅以通知形式存在** → 低优先级。通知文本包含"即将响铃/正在响铃"已足够识别。等有实际需求再做 ContentObserver 方案。

**#8 user_id 硬编码** → 多用户时处理，当前不碰。

**#9 `desktop.git.merge` 不在目录** → 更新 CLAUDE.md。

---

## 五、实施顺序

```
Phase 1: 基础设施（依赖最少，无新 AI 调用）
  ├── 1.1 修 #21 Preprocessor 状态泄漏 bug
  ├── 1.2 修 #19 #15 睡眠检测滑动窗口（stats.py）
  ├── 1.3 扩展 #18 噪声过滤
  └── 1.4 改触发链：日报在 00:01 最后小时块后触发

Phase 2: 小时统计（核心新功能）
  ├── 2.1 新建 hourly.py（prompt builder + AI 调用 + JSON 解析）
  ├── 2.2 迁移 summarizer.py 事件格式化逻辑
  ├── 2.3 注册 hourly cron job + 存储 + API endpoint
  └── 2.4 验证：跑一次小时统计，检查 JSON 格式和质量

Phase 3: 日报改数据源
  ├── 3.1 pipeline.py 日报改为读 ai.stats.hourly
  ├── 3.2 验证：跑一次日报告，对比新旧质量
  └── 3.3 改为 00:01 自动链接触发

Phase 4: 清理
  ├── 4.1 删除 summarizer.py + insights.py
  ├── 4.2 删除 ai.summary.interval 相关逻辑
  ├── 4.3 更新 CLAUDE.md 事件目录（#9）
  └── 4.4 验证周/月报告链路（#7）

Phase 5: 采集器修复（Android + Desktop）
  ├── 5.1 排查 #3 desktop.app.foreground
  ├── 5.2 排查 #4 android.sensor.activity
  ├── 5.3 排查 #5 desktop.shell.command
  ├── 5.4 降低 #1 步数采样频率
  ├── 5.5 增强 #2 GPS 采集频次
  └── 5.6 修 #10 #11 #12 Android 端小问题
```

---

## 六、关键 AI Prompt 设计

### 6.1 小时统计 SYSTEM_PROMPT（hourly.py）

```
你是 Zendo 个人数据助手。你会收到用户过去一小时内的手机+电脑行为事件。

输出严格 JSON（不要 Markdown 代码块）。

{
  "hourly": { 本小时的增量数字 },
  "cumulative": { 当天的累计数字，基于上一小时累计 + 本小时增量 },
  "narrative": "1-2 句中文叙述，说清楚这个小时主要在做什么，有什么值得注意的变化",
  "top_apps": [...],
  "git_commits": [...],
  "important_notifications": [...],
  "patterns": [...]
}

输入包含：
1. 本小时的原始事件（已过滤噪声）
2. 前 1-2 小时的完整统计块（上下文，不要割裂理解）
3. 上小时的 cumulative 数字（用于计算当天累计）

注意：
- 通知中如果出现支付/银行/美团/闹钟等，请提取到 important_notifications
- 如果检测到连续息屏 > 15 分钟，标记为 rest
- 小时之间不要割裂——一个活动跨小时要体现在两边的 narrative 中
```

### 6.2 日报 SYSTEM_PROMPT（pipeline.py，已有，微调）

当前 UNIFIED_SYSTEM_PROMPT 基本够用。改动：
- 数据源从"原始事件摘要"改为"24 个 ai.stats.hourly 块"
- 去掉关于事件类型的详细说明（小时统计已经处理好了）
- Prompt 可以更短

---

## 七、前端改动

### 7.1 当前调用

| 接口 | 用途 | 频率 |
|------|------|------|
| `GET /overview/default?date=` | overview 文字 + stat cards | 页面加载 |
| `GET /stats/default?period=today&with_insights=true` | stats 数字 + insights | 页面加载 |
| `POST /summary/default/{date}` | 手动触发日报 | 用户点击按钮 |

### 7.2 改后调用

| 接口 | 用途 | 频率 |
|------|------|------|
| `GET /summary/default/daily?date=` | overview + insights + stats cards + 日报全文 | 页面加载 |
| `GET /hourly/default?date=` | 每小时详细（narrative + 事件列表 + 数字） | 页面加载 |
| `GET /stats/default?period=today` | 实时数字面板（改读 hourly 缓存，不再调 AI） | 定时轮询/页面加载 |
| `POST /summary/default/daily/{date}` | 手动触发日报 | 用户点击按钮 |

### 7.3 改动点

1. 删掉 `/overview` 请求，overview 文字和 cards 从 `/summary/default/daily` 的 `overview` + `stats` 字段读
2. 删掉 `/stats` 请求里的 `with_insights=true`，insights 从 `/summary/default/daily` 读
3. **快照功能**：当前快照读的是 `/events/default?type=ai.summary.interval`，按小时分组显示 AI 小结文本。`ai.summary.interval` 删除后，改为读 `/hourly/default?date=`。每个小时块的数据更丰富——narrative + git commits + 重要通知 + 统计数字。"查看详情"展开后展示结构化字段，不再是原始事件列表。
4. 手动触发按钮的 POST 路径改为 `/summary/default/daily/{date}`

### 7.4 `/stats` 后端改动

当前 `/stats` 每次请求从原始事件重算。改为读最新 `ai.stats.hourly` 的 `cumulative` 字段，毫秒级响应，不再调 `compute_stats()`。

---

## 八、待确认项

| # | 问题 | 状态 |
|---|------|------|
| 1 | `ai.stats.hourly` 的 cumulative 字段：AI 从上下文 + 前小时累计推算，后端做校验兜底 | 已确认 |
| 2 | 凌晨空小时（0 事件）不调 AI，直接写空块 | 已确认 |
