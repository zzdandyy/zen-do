# Daily ReAct 日终总结 — 技术方案

## 一、目标

把 Daily Summary 从单次 LLM 调用升级为 ReAct 循环，让 LLM 在推理过程中主动查询数据，产出质量更高的分析。

## 二、为什么是 Daily？

| 层级 | 用 ReAct？ | 理由 |
|------|-----------|------|
| 消费兜底 | 不需要 | 专项 flash 单次调用，question→answer 足够 |
| Hourly | 不适合 | 24次/天，加 ReAct 延迟不可接受（上一小时没跑完下一小时就到了） |
| **Daily** | ✅ | 一天只跑一次，数据量大需要挖掘，多 2-4 次调用成本忽略不计 |

## 三、整体流程

```
Daily Job 触发 (00:01 或手动)
  │
  ├─ 1. Python 侧预处理
  │     - 读 24 个 Hourly Blocks
  │     - compute_stats() 精确全天统计
  │     - 构建初始 context（分组数据 + 统计摘要）
  │
  ├─ 2. ReAct 循环 (max 5 轮)
  │     ┌─────────────────────────────────────┐
  │     │ LLM 思考 → 发现信息缺口 → 调 Tool   │
  │     │   ↓                                │
  │     │ Tool 返回数据                       │
  │     │   ↓                                │
  │     │ LLM 再思考 → 还需更多？→ 再调 Tool  │
  │     │   ↓                                │
  │     │ 信息足够 → 输出最终 JSON            │
  │     └─────────────────────────────────────┘
  │
  └─ 3. 存储 ai.summary.daily
```

## 四、Tool 设计

LLM 可以调用以下 5 个工具来钻取数据：

### Tool 1: `expand_hour`

**用途**：深入查看某个小时的完整数据

**参数**：
```json
{
  "hour": 14  // 0-23，要查看的小时
}
```

**返回**：
```json
{
  "hour": 14,
  "narrative": "继续编写后端代码，完成了 API 接口",
  "stats": {
    "steps_delta": 0,
    "coding_minutes": 45,
    "screen_minutes": 52,
    "notification_count": 12,
    "spent": 0
  },
  "git_commits": [
    {"ts": "14:15", "repo": "zen-do", "message": "feat: add user auth", "diff": "+45 -12"},
    {"ts": "14:50", "repo": "zen-do", "message": "fix: token refresh", "diff": "+8 -3"}
  ],
  "important_notifications": [
    {"ts": "14:30", "app": "微信", "title": "老板: 进度怎么样了"}
  ],
  "consumption_items": [],
  "browser_visits": [
    {"ts": "14:20", "domain": "github.com", "title": "Pull Request #42"}
  ],
  "patterns": [
    {"type": "work_session", "start": "14:00", "end": "14:50", "description": "专注编码 45 分钟"}
  ]
}
```

**触发场景**：LLM 在初始 context 里只看到小时的 narrative 摘要，想深入了解某个小时的细节。

### Tool 2: `compare_date`

**用途**：获取另一个日期的统计数据用于对比

**参数**：
```json
{
  "date": "2026-06-15"  // 对比日期
}
```

**返回**：
```json
{
  "date": "2026-06-15",
  "stats": {
    "steps": 1554,
    "coding_minutes": 192,
    "total_spent": 22.0,
    "screen_minutes": 245,
    "notification_count": 286,
    "sleep_hours": 7.5
  },
  "overview": "昨天是高强度工作日，上午通勤后投入编码...",
  "insights": [
    {"type": "work", "title": "高效编码日", "detail": "..."}
  ]
}
```

**触发场景**：LLM 想对比今天和昨天的数据，发现异常变化。

### Tool 3: `get_distribution`

**用途**：获取某个指标的全天逐小时分布

**参数**：
```json
{
  "metric": "coding_minutes"  // steps | coding_minutes | screen_minutes | notification_count | steps_delta
}
```

**返回**：
```json
{
  "metric": "coding_minutes",
  "total": 120,
  "by_hour": [
    {"hour": 0, "value": 0},
    {"hour": 1, "value": 0},
    ...
    {"hour": 9, "value": 30},
    {"hour": 10, "value": 45},
    {"hour": 11, "value": 0},
    ...
    {"hour": 23, "value": 0}
  ],
  "peak_hour": 10,
  "peak_value": 45
}
```

**触发场景**：LLM 想了解某个维度的时段分布，比如"编码集中在哪个时段"、"通知什么时间最密集"。

### Tool 4: `get_event_summary`

**用途**：获取全天的关键事件摘要（去重、排序后的）

**参数**：
```json
{
  "category": "git"  // git | notification | consumption | browser | voice
}
```

**返回**（以 git 为例）：
```json
{
  "category": "git",
  "total": 8,
  "items": [
    {"ts": "09:15", "repo": "zen-do", "message": "feat: user auth", "diff": "+45 -12"},
    {"ts": "10:30", "repo": "zen-do", "message": "fix: token bug", "diff": "+8 -3"},
    ...
  ]
}
```

**触发场景**：LLM 想汇总全天某一类事件，而不是逐个小时去看。

### Tool 5: `get_patterns`

**用途**：获取系统预检测的行为模式（供 LLM 参考或反驳）

**参数**：
```json
{
  "type_filter": "all"  // all | sleep | work_session | commute | nap | exercise
}
```

**返回**：
```json
{
  "patterns": [
    {"type": "sleep", "start": "00:11", "end": "06:21", "duration_minutes": 369, "confidence": "low"},
    {"type": "work_session", "start": "09:15", "end": "11:50", "duration_minutes": 155, "confidence": "high"},
    {"type": "nap", "start": "12:30", "end": "13:15", "duration_minutes": 45, "confidence": "medium"}
  ],
  "summary": "3 个模式: 1 睡眠 + 1 工作时段 + 1 午睡"
}
```

**触发场景**：LLM 验证或挑战系统预判的模式。

---

## 五、ReAct 循环

```
Round 1: LLM 接收初始 context → 思考 → 决定是否需要更多数据
Round 2-N: LLM 调用 tool → 收到结果 → 思考 → 继续或结束
Final: LLM 输出最终 JSON
```

### 初始 Context

```markdown
日期: 2026-06-16
全天统计 (精确，无需你验证):
- 步数: 787 | 编码: 120min | 屏幕: 132min | 消费: ¥0 | 通知: 286条 | 睡眠: 6.2h

每小时摘要:
  00:00 — 睡眠中
  01:00 — 睡眠中
  ...
  09:00 — 起床，查看手机，处理通知
  10:00 — 开始编码，主要在用 VS Code
  ...

系统检测到的模式:
  - [sleep] 00:11-06:21 睡眠 369min (置信度: low)
  - [work_session] 09:15-11:50 专注编码 155min (置信度: high)

你可以使用以下工具来获取更详细的数据:
- expand_hour(hour) — 深入查看某个小时
- compare_date(date) — 对比其他日期
- get_distribution(metric) — 指标分布
- get_event_summary(category) — 关键事件汇总
- get_patterns(type_filter) — 行为模式

请开始分析。如果当前信息足够，直接输出最终 JSON。
```

### 循环终止条件

1. LLM 返回最终 JSON（不含 tool call）
2. 达到最大轮次 5 → 强制要求 LLM 输出 JSON
3. 单次循环超时 30s → 降级为单次调用

### System Prompt

```
你是 Zendo，个人数据分析师。用户是需要通勤上班的程序员。

你会收到全天的结构化数据，以及一组可以查询数据的工具。
请用 ReAct 方式工作：
1. 阅读数据，发现值得深入的点
2. 如果有信息缺口，使用工具查询
3. 收集足够信息后，输出最终日终总结

## 输出要求
当你准备好输出时，请直接输出以下 JSON（不要包含在 tool call 中）:

{
  "overview": "2-3 句温暖中文概述",
  "insights": [
    {
      "type": "health|work|consumption|anomaly|achievement",
      "level": "info|warning|praise",
      "title": "≤20字",
      "detail": "≤50字，含数据",
      "suggestion": "≤30字（可选）"
    }
  ],
  "summary": "完整 Markdown，时间线叙述 + 数据亮点"
}

## 分析维度
- 对比昨天，发现变化
- 发现异常模式（如编码突然中断、异常的消费）
- 关联跨端数据（手机行为 + 电脑行为）
- 不要编造数据，用工具验证不确定的判断

## 工具使用原则
- 每个工具调用前，先想清楚"我想知道什么"
- 如果返回的数据已经足够，直接输出结论
- 不要重复查询同一数据
- 最多调用 3 个工具
```

---

## 六、实现方式

### 方案 A：原生 Tool Use

DeepSeek Anthropic-compatible API 支持 tool use。按照 Anthropic Messages API 规范传递 `tools` 参数：

```python
body = {
    "model": "deepseek-v4-pro",
    "max_tokens": 3072,
    "messages": messages,
    "tools": [
        {
            "name": "expand_hour",
            "description": "获取某个小时的完整数据，包括 git 提交、通知、消费、浏览器访问",
            "input_schema": {
                "type": "object",
                "properties": {
                    "hour": {"type": "integer", "description": "小时 (0-23)"}
                },
                "required": ["hour"]
            }
        },
        // ... 其他 4 个 tools
    ],
    "thinking": {"type": "disabled"},
}
```

**问题**：DeepSeek 的 Anthropic-compatible API 是否完整支持 tool use？可能只支持 messages 基础字段，tools 参数会被忽略或报错。

### 方案 B：Prompt 内 Tool（降级方案）

不依赖 API 原生 tool use，用 prompt 模拟 ReAct：

```
每次回复格式:
1. 如果还需要数据:
   THOUGHT: <你的推理>
   TOOL: expand_hour(14)
   
2. 如果已经足够:
   直接输出 JSON
```

Python 侧解析回复，如果有 `TOOL: xxx` 就执行查询，把结果拼回去继续对话。

**优点**：不依赖 API 能力，任何时候都能用  
**缺点**：需要写解析器，LLM 可能不遵守格式

### 建议

先试方案 A（原生 tool use），如果 DeepSeek 不支持，降级到方案 B。

---

## 七、降级策略

```
try:
    result = await react_loop(blocks, stats, max_rounds=5)
except ReactTimeout:
    logger.warning("ReAct timed out, falling back to single call")
    result = await single_call(blocks, stats)
except ToolUseNotSupported:
    logger.warning("Tool use not supported, using prompt-based ReAct")
    result = await prompt_react_loop(blocks, stats, max_rounds=5)
```

- 单次 ReAct 调用超时 30s
- 总超时 90s → 降级为单次调用
- 单次调用失败 → 记录错误，不影响其他作业

---

## 八、成本估算

| 场景 | 调用次数 | 说明 |
|------|---------|------|
| 理想情况 | 2-3 次 | LLM 调 1-2 次 tool + 最终输出 |
| 正常情况 | 3-4 次 | 调 2-3 次 tool + 最终输出 |
| 降级 | 1 次 | 超时或出错，回退单次调用 |

每次调用 deepseek-v4-pro，max_tokens=3072。和现在的单次调用比，日常增加 2-3 次调用，成本可忽略。

---

## 九、实施步骤

1. **验证 Tool Use**：写一个简单测试，确认 DeepSeek Anthropic API 支持 tools 参数
2. **实现 5 个 Tool**：`server/ai/tools.py`，全部是纯数据查询（不调外部 API）
3. **实现 ReAct 循环**：`server/pipeline.py` 新增 `_generate_daily_react()`
4. **降级逻辑**：超时/失败 → 回退到现在的单次调用
5. **测试**：跑几次手动 daily 看输出质量
