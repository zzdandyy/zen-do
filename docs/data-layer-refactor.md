# 数据层重构方案

## 目标

把 LLM 从"计算+提取"中解放，让它只做"理解+叙述"。

---

## 一、消费 Python 侧提取

### 现状

`_format_event()` 把消费通知当普通通知处理：

```
[通知] 微信: 支付成功 | ¥22.00
[通知] 美团: 订单已支付
```

LLM 需要在几十条通知里自己识别哪些是消费、金额多少。

### 改动

在 `_format_event()` 里新增消费专用格式化：

**第一层：正则拦截（覆盖 80%）**

```python
import re

# 金额模式
AMOUNT_PATTERNS = [
    r'¥\s*(\d+(?:\.\d{1,2})?)',          # ¥22.00, ¥ 22
    r'￥\s*(\d+(?:\.\d{1,2})?)',         # ￥22.00
    r'(\d+(?:\.\d{1,2})?)\s*元',          # 22元, 22.00元
    r'消费\s*(\d+(?:\.\d{1,2})?)',        # 消费22.00
    r'支付\s*(\d+(?:\.\d{1,2})?)',        # 支付22.00
    r'付款\s*(\d+(?:\.\d{1,2})?)',        # 付款22.00
]

# 分两类关键词，收紧 flash 触发条件
APP_WORDS = [
    '美团', '饿了么', '淘宝', '京东', '拼多多', '滴滴',
    '星巴克', '麦当劳', '肯德基', '瑞幸',
    '微信支付', '支付宝', 'alipay',
]
ACTION_WORDS = ['支付', '付款', '扣款', '账单', '消费', '交易成功', '¥', '￥']
```

提取逻辑：
1. 通知同时命中 `APP_WORDS` + `ACTION_WORDS` → 进入消费分支
2. 正则匹配到金额 → 直接输出 `[消费] 商品 ¥金额`
3. 命中两类词但正则无金额 → 标记 `[消费-待确认]`，进入 flash 兜底

不进入消费分支的情况：
- `淘宝: 您的订单已发货` — 命中 APP_WORDS 但无 ACTION_WORDS → 普通通知
- `美团: 骑手距您 1.5km` — 同上 → 普通通知

**第二层：flash 兜底（仅处理 [消费-待确认]）**

一小时内收集所有 `[消费-待确认]` 的通知，批量调一次 flash：

```
prompt: "以下是几条可能涉及消费的通知，请提取消费信息:
1. 美团: 订单已支付
2. 微信: 付款成功
请输出 JSON: [{"item": "商品", "amount": 金额}]，无金额填 0"
```

无消费的通知返回 `amount: 0`，Python 侧将其降级为普通通知，不写入 consumption_items。

### 输出示例

```
[消费] 美团外卖 ¥22.00              ← 正则直接命中
[消费-待确认] 美团: 订单已支付        ← 进入 flash 批量确认
```

### 影响范围

- `server/ai/hourly.py` — `_format_event()` 新增消费分支
- `server/ai/hourly.py` — 新增 `_extract_consumption_from_notifications()` 批量 flash 调用
- `HOURLY_SYSTEM_PROMPT` — 删除"从通知提取消费"指令，改为"消费数据已预提取，直接引用"

---

## 二、通知分级

### 现状

所有通知原文逐条塞给 LLM：

```
08:30 [通知] 微信: 老板: 今天开会
08:31 [通知] B站: 你关注的主播开播了
08:32 [通知] 抖音: 有人赞了你的评论
08:33 [通知] 微信: 公众号推送
08:34 [通知] B站: 新视频推荐
... (每小时 30-50 条)
```

### 改动

`_format_event()` 里对 `android.notification.posted` 做分类：

**判断规则**（Python 侧）：

```python
# 重要 app — 金融/通讯/出行类，值得关注
IMPORTANT_APPS = [
    '银行', '支付', '支付宝', 'alipay',
    '闹钟', '时钟', '日历', '天气',
    '滴滴', '铁路12306', '航旅', '航班',
    '企业微信', '钉钉', '飞书', 'teams',
]

# 重要内容特征 — 命中了就标重要，不管来源 app
IMPORTANT_CONTENT = [
    '验证码', '支付', '¥', '￥', '快递', '航班',
    '医院', '挂号', '会议', '提醒', '报销', '面试',
    'offer', '合同', '账单', '还款',
]

# 明确娱乐类 — 直接进统计
ENTERTAINMENT_APPS = [
    'bilibili', '抖音', '小红书', '微博', '知乎',
    '快手', '腾讯视频', '爱奇艺', '优酷',
    '斗鱼', '虎牙', '头条', '今日头条',
]
```

**三级分流逻辑**：

```
通知进入
  │
  ├─ app 在 IMPORTANT_APPS 中 → 重要，保留原文
  │    OR 标题/内容命中 IMPORTANT_CONTENT → 重要，保留原文
  │    OR app 是微信 且 标题含 IMPORTANT_CONTENT → 重要，保留原文
  │
  ├─ app 在 ENTERTAINMENT_APPS 中 → 进通知统计
  │
  └─ 其他 (包括普通微信/公众号) → 进通知统计
```

**微信处理原则**：不试图在 Python 侧区分公众号 vs 私聊。只有标题命中明确内容特征（如"会议"、"报销"、"面试"）时才标重要。无法确认来源的微信通知统一进统计 `微信(N)`，不给原文。这样即使公众号推送被误留在统计里也无害，不会污染 LLM 注意力。

### 输出格式

在 hourly prompt 里改为：

```
📱 重要通知 (2条):
  08:30 微信: 老板: 今天开会
  09:15 招商银行: 信用卡还款提醒

📱 通知统计:
  31条: 微信(12), B站(8), 抖音(5), 微博(3), 其他(3)
```

### 影响范围

- `server/ai/hourly.py` — `_format_event()` 新增分类逻辑
- `server/ai/hourly.py` — prompt 构建时通知分两块渲染
- `HOURLY_SYSTEM_PROMPT` — 删除"提取重要通知"指令

---

## 三、Hourly Prompt 数据结构重构

### 现状

事件按时间线平铺：

```
08:30 [设备] 屏幕亮起
08:30 [使用] 前台: 微信
08:31 [通知] 微信: 老板: 今天开会
08:32 [步数] 累计 5200
08:33 [通知] B站: 直播开播
...
(50-80 行线性排列)
```

### 改动

不再平铺，按维度分组。LLM 拿到的 prompt 变为：

```
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
时间窗口: 2026-06-16 09:00-09:59 (北京时间)

## 已知数据 (精确，无需你计算)
| 指标 | 本小时 | 今日累计 |
|------|--------|----------|
| 步数 | +0 | 787 |
| 编码 | 45min | 120min |
| 屏幕 | 52min | 132min |
| 消费 | ¥0 | ¥0 |
| 通知 | 31条 | 286条 |
| 休息 | 0min | 372min |

## 📱 手机
勿扰: 关闭 | 解锁: 3次 | 前台切换: 5次
步数变化: 无 (5090 → 5090)
环境光: 14-36 lux

前台应用:
  微信 24min | B站 18min | 美团 5min

重要通知 (2条):
  08:30 微信: 老板: 开会
  09:15 招商银行: 还款提醒

通知统计: 31条 — 微信(12) B站(8) 抖音(5) 微博(3) 其他(3)

## 💻 桌面
前台: VS Code 45min | Terminal 8min
Git: 2 commits
  09:15 zen-do: feat: add user auth (+45 -12)
  09:50 zen-do: fix: token refresh (+8 -3)
编辑: 12 files (.py .ts .kt)
浏览器: github.com 15min | stackoverflow.com 8min

## 🔗 关键行为聚类
  - [前台固化] 09:15-09:50 持续停留在 VS Code
  - [物理静止] 本小时步数 0，设备未发生移动
  - [Git产出] 2 次提交 (feat: user auth, fix: token refresh)

## 📝 上小时上下文
  08:00 — 通勤中，地铁上刷B站
  上小时累计: {steps: 787, coding: 75, ...}

请输出 JSON (不要 Markdown 代码块):
{
  "narrative": "1-2 句中文叙述",
  "patterns": [
    {"type": "nap|commute|exercise|work_session|fragmented", "start": "HH:MM", "end": "HH:MM", "description": "简述"}
  ]
}
```

### 关键变化

| 之前 | 之后 |
|------|------|
| 线性时间线 50-80 行 | 分组摘要 + 精简时间线 |
| LLM 自己算数字 | **数字已知常量** |
| LLM 输出 15 字段 (hourly/cumulative/narrative/top_apps/git/notifications/consumption/patterns) | **只输出 narrative + patterns** |
| 通知全量原文 | 重要单列 + 娱乐统计 |
| LLM 识别消费 | **消费由 Python 预提取** |
| 系统给结论 "编码时段" | **系统给聚合特征，LLM 自己推导** |
| `important_notifications` 由 LLM 填充 | **由 Phase 1/2 Python 硬编码填充，LLM 不管** |
| `consumption_items` 由 LLM 填充 | **由 Phase 1 Python 硬编码填充，LLM 不管** |

### 职责边界

```
Python 负责 (不经过 LLM):
  - hourly: compute_stats() 本小时统计
  - cumulative: 上小时cumulative + 本小时increment
  - raw_stats: 完整 compute_stats 输出
  - top_apps: 前台应用排名
  - git_commits: 直接从 raw event 提取 (不需要 LLM 理解 commit message)
  - browser_visits: 直接从 raw event 提取
  - important_notifications: Phase 2 分级结果
  - consumption_items: Phase 1 提取结果

LLM 负责 (仅推理):
  - narrative: 本小时状态叙述，结合跨端数据
  - patterns: 行为模式识别 (nap/commute/exercise/work_session/fragmented)
```

### 新 HourlyResult 结构

```python
@dataclass
class HourlyResult:
    date: str
    hour: int
    window_start: str
    window_end: str
    event_count: int
    noise_count: int
    # ── Python 精确计算 (硬编码，不经 LLM) ──
    hourly: dict
    cumulative: dict
    raw_stats: dict
    top_apps: list[dict]
    git_commits: list[dict]
    browser_visits: list[dict]
    important_notifications: list[dict]   # Phase 2 产出
    consumption_items: list[dict]         # Phase 1 产出
    # ── LLM 输出 (仅推理) ──
    narrative: str
    patterns: list[dict]

---

## 四、实施顺序

```
Phase 1: 消费提取 (hourly.py)
  - _format_event() 新增消费分支
  - 正则拦截 + 批量 flash 兜底
  - 消费数据在 prompt 里当已知常量

Phase 2: 通知分级 (hourly.py)
  - _format_event() 新增分类逻辑
  - prompt 构建分两块渲染
  - HOURLY_SYSTEM_PROMPT 微调

Phase 3: Prompt 重构 (hourly.py)
  - 构建分组 prompt 格式
  - 数字剥离 (hourly/cumulative 由 Python 算)
  - HourlyResult 结构更新
  - HOURLY_SYSTEM_PROMPT 重写

Phase 4: Daily 适配 (pipeline.py)
  - _generate_daily_from_hourly() 适配新 hourly 格式
  - daily stats 直接用 compute_stats() 全天结果
  - 验证端到端
```

每个 phase 独立可测，执行完一个再下一个。
