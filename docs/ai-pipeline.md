# AI Pipeline 详细文档

## 三层架构总览

```
原始事件 (raw events)
  │
  ├─► 每小时 :01 ──► Hourly Job ──► ai.stats.hourly (24 blocks/day)
  │                      │
  │                      └─► H23 完成后自动触发 Daily Job
  │
  ├─► 每天 00:01 ──► Daily Job ──► ai.summary.daily (1 per day)
  │                   输入: 24 个 ai.stats.hourly blocks
  │
  ├─► 每周一 00:05 ──► Weekly Job ──► ai.summary.weekly
  │                   输入: 7 个 ai.summary.daily text
  │
  └─► 每月1日 00:10 ──► Monthly Job ──► ai.summary.monthly
                      输入: 4-5 个 ai.summary.weekly text
```

每层只依赖上一层输出，不直接读原始事件。

---

## 调度时序

| Job | 触发时间 | 说明 |
|-----|---------|------|
| Hourly | 每小时 :01 (UTC 对齐) | 处理上一个完整小时 (00:00-00:59) |
| Daily | 每天 00:01 | 也由 H23 hourly 链式触发 |
| Weekly | 每周一 00:05 | `days_of_week=[0]` |
| Monthly | 每月1日 00:10 | `days_of_month=[1]` |

Timezone: 所有时间用北京时间 (Asia/Shanghai, UTC+8)。调度用 `every_interval(minutes=60)` 而非 `every_hour()`，保证 UTC boundary 对齐。

---

## Layer 1: Hourly Stats

### 触发

- **定时**: 每小时 :01，由 scheduler 自动触发
- **手动**: `POST /summary/default/daily/{date}` 会 backfill 全天 24 小时
- **Backfill 脚本**: `server/backfill.py` 可重建历史数据

### 数据流

```
DB query ──► raw events for [target_hour]
         ──► noise filter (preprocessor._filter_noise)
         ──► _format_events_for_prompt() ──► 中文文本行
         ──► 拼接前 1-2 小时 ai.stats.hourly 作为上下文
         ──► AI call (deepseek-v4-pro, max_tokens=2048)
         ──► HourlyResult ──► ai.stats.hourly event 存入 DB
```

### 空小时处理

如果某个小时 0 事件，跳过 AI 调用，写入一个最小块，carry forward 上一小时的 cumulative：

```json
{
  "date": "2026-06-16", "hour": 4,
  "event_count": 0, "noise_count": 0,
  "hourly": {"steps_delta": 0, "coding_minutes": 0, "git_commits": 0,
             "notification_count": 0, "spent": 0.0, "screen_minutes": 0, "rest_minutes": 0},
  "cumulative": { /* 上一小时的 cumulative */ },
  "narrative": "", "top_apps": [], "git_commits": [],
  "important_notifications": [], "browser_visits": [],
  "consumption_items": [], "patterns": []
}
```

### 噪声过滤 (preprocessor)

对 10 种高频事件类型做 5 分钟桶去重：
- `android.sensor.steps`, `android.sensor.activity`, `android.sensor.ambient`
- `android.location.position`, `android.usage.foreground`
- `android.sensor.battery` (确实在 preprocessor 的 noise list 里)
- `desktop.system.stats`, `desktop.browser.idle`
- `android.notification.removed`

同一类型同一 5 分钟桶内只保留第一条。

### System Prompt (HOURLY_SYSTEM_PROMPT)

```
你是 Zendo 个人数据助手。你会收到用户过去一小时内的手机+电脑行为事件，以及前 1-2 小时的统计作为上下文。

请输出严格 JSON（不要 Markdown 代码块）:

{
  "narrative": "1-2 句中文，说清楚这个小时主要在做什么，有什么变化。跨小时的活动要体现连续性",
  "hourly": {
    "steps_delta": 0,       // 本小时步数增量
    "coding_minutes": 0,    // 编码分钟数
    "git_commits": 0,       // git 提交数
    "notification_count": 0, // 通知数
    "spent": 0.0,           // 消费金额
    "screen_minutes": 0,    // 屏幕分钟数
    "rest_minutes": 0       // 休息分钟数
  },
  "cumulative": {
    "steps": 0,             // 当天累计（从 0 点起）
    "coding_minutes": 0,
    "git_commits": 0,
    "notification_count": 0,
    "total_spent": 0.0,
    "screen_minutes": 0,
    "rest_minutes": 0
  },
  "top_apps": [{"name": "应用名", "minutes": 0}],
  "git_commits": [{"ts": "HH:MM", "repo": "仓库名", "message": "commit message", "diff": "+N -M"}],
  "important_notifications": [{"ts": "HH:MM", "app": "应用名", "title": "通知标题", "text": "通知内容"}],
  "browser_visits": [{"ts": "HH:MM", "domain": "域名", "title": "页面标题"}],
  "consumption_items": [{"ts": "HH:MM", "item": "商品/服务", "amount": 0.0, "category": "food/transport/shopping/entertainment/other"}],
  "patterns": [{"type": "nap|commute|exercise|work_session", "start": "HH:MM", "end": "HH:MM", "description": "简述"}]
}
```

### User Prompt 模板

```
时间窗口: {date_str} {hour}:00 - {hour}:59 (北京时间)
本小时事件数: {N} (过滤噪声 {M} 条)

前几个小时统计 (上下文):
--- 前第 {i} 个小时的统计 ---
前小时 narrative: ...
前小时 cumulative: {...}
前小时 git 提交: [...]
前小时重要通知: [...]

上小时累计数字:
{prev_cumulative json}

本小时事件:
{事件文本行，每条 HH:MM [类别] 内容}

请生成本小时的结构化统计 JSON。
```

### 事件文本格式化 (_format_event)

42 种事件类型 → 中文文本行。例：

| 事件类型 | 输出示例 |
|---------|---------|
| `android.device.screen_on` | `08:30 [设备] 屏幕亮起` |
| `android.sensor.steps` | `08:31 [步数] 累计 7345` |
| `android.notification.posted` | `12:00 [通知] 微信: 付款成功 | ¥22.00` |
| `desktop.git.commit` | `14:20 [git] zen-do: commit - fix: sleep query timezone (+9 -6)` |
| `desktop.app.foreground` | `14:20 [活跃] 前台: VS Code, 项目: zen-do, 窗口: main.py, 停留 120s` |
| `android.usage.foreground` | `12:30 [使用] 前台: 美团, 上一app使用 45s` |
| `mobile.voice` | `18:00 [voice] (30s) 今天买了咖啡 22 块` |
| `ai.parsed` | `18:01 [消费] 咖啡 ¥22 (food)` |

跳过的类型：`android.notification.removed`, `desktop.browser.idle`, `ai.summary.*`, `ai.stats.hourly`

### 关键规则 (来自 prompt)

- 步数计算：`hours_delta = 本小时最后累计 - 本小时第一累计`，传感器不归零
- cumulative = 上小时 cumulative + 本小时 hourly 增量。当天第一个小时清零
- 通知中提取支付/银行/美团/饿了吗/闹钟/天气 → important_notifications
- 消费从通知标题含"支付"或"¥"中提取 → consumption_items
- 连续息屏 > 15min + 环境光暗 → rest
- 步数↑ + WiFi切换 → commute

### 模型

- 模型: `deepseek-v4-pro`
- max_tokens: 2048
- API: `https://api.deepseek.com/anthropic/messages`
- thinking: disabled (`"thinking": {"type": "disabled"}`)

---

## Layer 2: Daily Summary

### 触发

- **定时**: 每天 00:01
- **链式**: H23 hourly job 完成后自动调用
- **手动**: `POST /summary/default/daily/{date}`

### 数据流

```
DB query ──► 24 个 ai.stats.hourly blocks (for target_date)
         ──► 提取: cumulative (last block), hourly narratives,
         │         git_commits, important_notifications,
         │         consumption_items, patterns
         ──► 拼接为 structured text prompt
         ──► AI call (deepseek-v4-pro, max_tokens=3072)
         ──► ai.summary.daily event 存入 DB
```

### System Prompt (UNIFIED_SYSTEM_PROMPT)

```
你是 Zendo，个人数据分析师。用户是需要通勤上班的程序员。

你的任务是根据用户全天手机+电脑自动采集的事件数据，生成一份完整的日终报告。

## 输出格式
{
  "overview": "2-3句温暖中文概述，总结今天 vs 昨天的关键变化",
  "insights": [
    {
      "type": "health|work|consumption|anomaly|achievement",
      "level": "info|warning|praise",
      "title": "不超过20字的标题",
      "detail": "不超过50字的具体描述，包含数据",
      "suggestion": "不超过30字的建议（可选）"
    }
  ],
  "summary": "完整的 Markdown 日终总结，包含时间线叙述、关键发现、数据亮点"
}

## 用户画像
- 程序员，需要通勤上班
- 主要使用 VS Code / Terminal 写代码
- 手机日常：微信、B站、抖音、浏览器
- 可能随时午睡、外出、下班

## 时区 & 时段判断
- 所有时间是北京时间 (UTC+8)
- 6-9点：起床、通勤 / 9-12点：上午工作 / 12-14点：午休 / 14-18点：下午工作
- 18-21点：下班、通勤、晚餐 / 21-0点：晚间 / 0-6点：睡眠

## 关联规则
- 步数↑ + WiFi切换 = 通勤/外出
- git提交 + 文件编辑 + 浏览器查资料 = 写代码
- 锁屏 + 无步数 + 持续30分钟以上 = 休息/睡觉
- 通知密集 + 应用频繁切换 = 碎片化/摸鱼
- 勿扰模式 = 专注或睡觉

## 总结要求
- 使用温暖、亲切的中文语气
- 按时间顺序叙述
- 关联手机+电脑事件，讲述完整故事而非罗列
- 发现异常或值得关注的模式请指出
- summary 部分使用 Markdown 格式，分段清晰
- insights 部分 2-5 条，每种 type 最多2条
- overview 部分严格 2-3 句话
```

### User Prompt 结构

```
日期: {date_str}
小时统计块: 24 个

## 全天累计统计
- steps: 0
- coding_minutes: 0
...

## 检测到的行为模式
- HH:MM-HH:MM [type] description

## 每小时叙述
  00:00 — (narrative)
    [git] ts message
    [通知] ts app: title
    [消费] ts item ¥amount
  01:00 — ...

请生成今天的日终总结 JSON。
```

### stats 合并

每日 stats 从两块合并：
```python
final_stats = {**raw_stats, **cumulative}
```
- `raw_stats` — 最后一小时 `compute_stats()` 输出 (补充字段如 sleep, top_apps, notification_by_app)
- `cumulative` — AI 跟踪的当天累计 (steps, coding_minutes, total_spent 等)

### 模型

- 模型: `deepseek-v4-pro`
- max_tokens: 3072
- thinking: disabled

---

## Layer 3: Weekly/Monthly Summary

### Weekly

- **触发**: 每周一 00:05
- **输入**: 7 天的 `ai.summary.daily` text (不读 hourly blocks)
- **System Prompt (WEEKLY_SYSTEM_PROMPT)**:

```
你是 Zendo，个人数据分析师。用户是程序员。

根据一周每天的结构化数据摘要，生成周报。

输出 JSON:
{
  "overview": "本周 2-3 句概述",
  "insights": [...],
  "summary": "完整 Markdown 周报，包含每日概览、趋势分析、工作产出、生活习惯、下周建议"
}

## 周报要求
- 按天回顾（每天1-2句）
- 本周关键指标总量：编码时间、步数、消费、睡眠
- 与上周对比
- 发现趋势和异常
- 提出下周改进建议
```

### Monthly

- **触发**: 每月1日 00:10
- **输入**: 4-5 周的 `ai.summary.weekly` text
- **System Prompt (MONTHLY_SYSTEM_PROMPT)**:

```
你是 Zendo，个人数据分析师。用户是程序员。

根据一个月各周的结构化数据摘要，生成月报。

输出 JSON:
{
  "overview": "本月 2-3 句概述",
  "insights": [...],
  "summary": "完整 Markdown 月报，包含各周概览、月度趋势、工作主题、生活维度、下月建议"
}

## 月报要求
- 按周回顾（每周1-2句）
- 月度关键指标趋势
- 识别月度工作主题和产出
- 运动、消费、睡眠等生活维度
- 下月展望
```

### User Prompt 模板 (weekly)

```
以下是本周 ({target_date}) 每天的数据摘要:

{daily summaries text}

请生成本周周报。
```

### 模型

- 模型: `deepseek-v4-pro`
- max_tokens: 3072
- thinking: disabled

---

## Voice Parser (语音解析)

### 触发

- **事件驱动**: 当收到 `mobile.voice` 事件时自动触发
- **手动**: `POST /parse-voice/{user_id}?event_id={event_id}`

### System Prompt

```
你是一个个人数据助手。你的任务是从用户的语音记录中提取结构化信息。

返回一个 JSON 对象:
{
  "todos": [{"title": "任务标题", "note": "备注", "deadline": "今天/明天/本周/null"}],
  "consumptions": [{"item": "物品名称", "amount": 金额数字, "category": "food/drink/other"}],
  "commands": [{"action": "操作名称", "target": "目标服务"}],
  "notes": [{"content": "想法或笔记内容"}]
}

规则：
- 如果某个类别没有内容，返回空数组 []
- 不要编造用户没说过的内容
- 金额使用数字类型
- deadline 没有明确时间填 null
```

### 模型

- 模型: `deepseek-v4-flash`
- max_tokens: 1024
- thinking: disabled

---

## AI 事件存储格式

所有 AI 生成的事件以 `ai.*` 事件类型存入 SQLite，通过 `event_type` 区分：

| event_type | 数据量 | 存储位置 |
|-----------|--------|---------|
| `ai.stats.hourly` | 24/day | events 表, raw_data 字段 |
| `ai.summary.daily` | 1/day | events 表 + summary_cache LRU |
| `ai.summary.weekly` | 1/week | events 表 + summary_cache LRU |
| `ai.summary.monthly` | 1/month | events 表 + summary_cache LRU |
| `ai.parsed` | 0-N/day | events 表, raw_data.result_type 区分类型 |

## API 读取路径

| 端点 | 数据来源 |
|------|---------|
| `GET /hourly/{uid}?date=` | 读 24 个 `ai.stats.hourly` events |
| `GET /stats/{uid}?period=today` | 最新 hourly block 的 cumulative + sleep 扩展窗口 |
| `GET /stats/{uid}?period=YYYY-MM-DD` | `compute_stats()` 实时计算当天原始事件 |
| `GET /overview/{uid}?date=` | today: hourly cumulative 实时 + sleep; past: daily cache |
| `GET /summary/{uid}/{period}?date=` | summary_cache → DB `ai.summary.{period}` fallback |
| `POST /summary/{uid}/{period}/{date}` | 手动触发 generate_summary() |
