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

# 消费关键词
CONSUMPTION_KEYWORDS = ['支付', '消费', '付款', '订单', '交易', '¥', '￥',
                         '美团', '饿了么', '淘宝', '京东', '拼多多', '滴滴',
                         '星巴克', '麦当劳', '肯德基', '瑞幸']
```

提取逻辑：
1. 通知标题含消费关键词 → 进入消费分支
2. 正则提取金额 → 有金额直接输出 `[消费] 商品 ¥金额`
3. 无金额 → 标记为 `[消费-待确认]`，稍后批量调 flash 确认

**第二层：flash 兜底（覆盖剩余 20%）**

一小时内所有 `[消费-待确认]` 的通知，拼接后调一次 flash（不是每条一条）：

```
prompt: "以下是几条可能涉及消费的通知，请提取消费信息:
1. 美团: 订单已支付
2. 微信: 付款成功
请输出 JSON: [{"item": "商品", "amount": 金额}]，无金额填 0"
```

### 输出格式

```
[消费] 美团外卖 ¥22.00
[消费-待确认] 美团: 订单已支付 → flash 批量确认后补充金额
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

**重要通知（保留原文）**：
- 支付/银行/金融类 app：微信支付、支付宝、银行 app、信用卡
- 闹钟/提醒/日历
- 天气
- 特定 app 的特定联系人（微信里家人/老板的 DM 标题不含 app 名，通过 app 名判断）
- 含"验证码"、"快递"、"航班"、"医院"、"会议"

**娱乐/普通通知（只给统计）**：
- B站、抖音、小红书、微博、知乎
- 微信公众号推送（非 DM）
- 系统通知
- 其他未命中重要规则的

**判断规则**（Python 侧）：

```python
IMPORTANT_APP_PATTERNS = [
    '银行', '支付', '支付宝', 'alipay',
    '闹钟', '时钟', '日历', '天气',
    '滴滴', '铁路12306', '航旅', '航班',
]

IMPORTANT_TITLE_PATTERNS = [
    '验证码', '支付', '¥', '￥', '快递', '航班',
    '医院', '挂号', '会议', '提醒',
]

ENTERTAINMENT_APPS = [
    'bilibili', '抖音', '小红书', '微博', '知乎',
    '快手', '腾讯视频', '爱奇艺', '优酷',
]
```

### 输出格式

在 hourly prompt 里改为：

```
📱 重要通知 (2条):
  08:30 [通知] 微信: 老板: 今天开会
  09:15 [通知] 招商银行: 信用卡还款提醒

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

## 🔗 系统预判 (供参考)
  09:15-09:50 编码时段 (35min, VS Code持续前台)

## 📋 原始事件 (时间线，供验证)
  09:01 [设备] 屏幕亮起
  09:01 [使用] 前台: 微信
  09:03 [通知] 微信: 老板: 今天开会
  09:15 [git] zen-do: feat: add user auth
  09:30 [活跃] 前台: VS Code, 项目: zen-do, 停留 900s
  09:50 [git] zen-do: fix: token refresh
  ...

## 📝 上小时上下文
  08:00 — 通勤中，地铁上刷B站
  上小时累计: {steps: 787, coding: 75, ...}

请输出 JSON:
{
  "narrative": "1-2 句中文叙述",
  "patterns": [...],
  "important_notifications": [...],   // 仅确认/补充 Python 未拦截到的
  "consumption_items": [...]          // 仅确认/补充 Python 未提取到的
}
```

### 关键变化

| 之前 | 之后 |
|------|------|
| 线性时间线 50-80 行 | 分组摘要 + 精简时间线 |
| LLM 自己算数字 | **数字已知常量**，LLM 不输出 hourly/cumulative |
| 通知全量原文 | 重要单列 + 娱乐统计 |
| LLM 识别消费 | **消费已预提取**，LLM 只做确认 |
| 无系统预判 | 包含系统预判模式（work_session 等） |
| LLM 输出 15 个字段 | 只输出 **narrative + patterns + _notifications + _items** |

### 数字剥离

新 `HourlyResult` 结构：

```python
@dataclass
class HourlyResult:
    date: str
    hour: int
    window_start: str
    window_end: str
    event_count: int
    noise_count: int
    # ── Python 精确计算 ──
    hourly: dict        # compute_stats() 结果
    cumulative: dict    # 上小时cumulative + 本小时增量
    raw_stats: dict     # 完整 compute_stats 输出
    top_apps: list[dict]
    # ── AI 输出 ──
    narrative: str
    git_commits: list[dict]           # AI 提取的 git 摘要
    important_notifications: list[dict]  # AI 补充的重要通知
    consumption_items: list[dict]        # AI 补充的消费
    patterns: list[dict]                 # AI 识别的行为模式
```

`hourly` 和 `cumulative` 不再由 LLM 输出，改为 Python 计算后直接填入。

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
