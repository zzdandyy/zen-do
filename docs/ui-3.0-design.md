# Zendo UI 3.0 — 技术设计文档

## 概述

重新设计 Zendo 桌面端和 Android 端的用户界面，核心目标：
1. **AI 驱动的概览** — 用 AI 生成"今日快评"替代干瘪的统计数字
2. **快照 / 全部切换** — 活动时间轴支持只看 interval summary 快照或看全部原始事件
3. **事件分页** — 活动 tab 独立，游标分页加载
4. **取消手动触发** — 总结只在凌晨自动生成，去掉手动按钮

---

## 1. 后端改动

### 1.1 事件接口 — 游标分页

```
GET /events/{user_id}?limit=50&cursor=<iso_timestamp>

Response 200:
{
  "events": [ ... ],
  "next_cursor": "2026-06-15T09:00:00Z" | null
}
```

- `cursor` 为上一页最后一条事件的 `timestamp`
- `next_cursor` 为 `null` 表示没有更多数据
- 默认 `limit=50`

### 1.2 新增：AI 概览接口

```
GET /overview/{user_id}?date=2026-06-15

Response 200:
{
  "text": "你今天走了8,230步，比昨天少了15%...",
  "stats": {
    "steps": 8230,
    "coding_minutes": 252.0,
    "total_spent": 35.0,
    "screen_minutes": 126.0,
    "notification_count": 47,
    "sleep_hours": 6.5
  },
  "cards": [
    { "key": "steps",           "icon": "👟", "label": "步数",   "value": "8,230",   "unit": "步", "compare": "-15%", "trend": "down" },
    { "key": "coding_minutes",  "icon": "💻", "label": "编码",   "value": "4.2",     "unit": "小时","compare": "+0.5h","trend": "up" },
    { "key": "total_spent",     "icon": "💰", "label": "消费",   "value": "35",      "unit": "元",  "compare": null,  "trend": null },
    { "key": "screen_minutes",  "icon": "📱", "label": "屏幕",   "value": "2.1",     "unit": "小时","compare": "-0.3h","trend": "down" },
    { "key": "notification_count","icon":"🔔","label": "通知",   "value": "47",      "unit": "条",  "compare": "+12", "trend": "up" },
    { "key": "sleep_hours",     "icon": "🛌", "label": "睡眠",   "value": "6.5",     "unit": "小时","compare": "-1h",  "trend": "down" }
  ]
}
```

- `text` 由 AI 根据 stats 数据生成 2-3 句中文概述（小模型、低延迟）
- `cards` 保留结构化数据供前端渲染可点击卡片
- 无 AI Key 时 `text` 返回 null，前端回退到纯卡片

### 1.3 总结接口 — 保持不变

```
POST /summary/{user_id}/{date}     # 手动生成日终总结
```

保留手动触发按钮在桌面端和 Android 端。

### 1.4 调度 — 保持不变

```
每 60 分钟 → interval summary
每天 00:00 → daily summary
每天 00:05 → weekly summary（仅周一有效）
每天 00:10 → monthly summary（仅 1 号有效）
```

---

## 2. 桌面端 Web UI

### 2.1 布局 — 三栏无滚动

```
┌─────────────────────────────────────────────────────────┐
│  Zendo                       6月15日 周一  ← 今天 →   ● │  ← 48px topbar
├──────────────┬──────────────────┬───────────────────────┤
│              │                  │                       │
│  ✨ 今日概览   │  🕐 活动          │  📊 统计              │
│  (flex: 4)   │  (flex: 3.5)    │  (flex: 2.5)         │
│              │                  │                       │
│  AI 概述文字  │  [快照 | 全部]    │  👟 8,230步 ↓15%     │
│  2-3 句话    │                  │  [点击展开详情]        │
│              │  09:00           │                       │
│              │  通勤中...       │  💻 编码 4.2h         │
│              │  [12 条 ▸]      │                       │
│              │                  │  💰 ¥35              │
│              │  10:00           │                       │
│              │  写代码...       │  🔔 47条              │
│              │  [8 条 ▸]       │                       │
│              │                  │  ─────────           │
│              │  (滚动分页)       │  💡 洞察              │
│              │                  │  ⚠️ 步数↓             │
│              │                  │  🎉 编码↑             │
└──────────────┴──────────────────┴───────────────────────┘
```

### 2.2 组件行为

| 组件 | 行为 |
|------|------|
| **AI 概览文本** | 加载 `/overview` 渲染，失败时显示纯卡片 |
| **统计卡片** | 点击弹出 Popover/展开行，显示对比数据和趋势 |
| **快照/全部切换** | 分段按钮，快照模式只显示 interval summary，全部模式显示原始事件 |
| **活动时间轴** | 首次加载 50 条，滚动到底部自动加载下一页 |
| **洞察** | 保持不变 |

### 2.3 文件

| 文件 | 改动 |
|------|------|
| `desktop-agent/web/index.html` | 加入快照/全部切换按钮，概览区域重构 |
| `desktop-agent/web/assets/style.css` | 新增 popover、切换按钮、分页加载样式 |
| `desktop-agent/web/assets/app.js` | 分页加载、快照/全部切换、AI 概览渲染 |

---

## 3. Android 端

### 3.1 导航 — 4 Tab

| Tab | 标签 | 图标 | 内容 |
|-----|------|------|------|
| 今日 | 今日 | Home | AI 概览 + 点击卡片 + 洞察 |
| 活动 | 活动 | List | 快照/全部切换 + 分页时间轴 |
| 总结 | 总结 | Star | 日/周/月切换 + Markdown 渲染 |
| 设置 | 设置 | Settings | 不变 |

### 3.2 各页面设计

#### 今日 (HomeScreen)

```
┌─────────────────┐
│ ✨ 今日概览       │
│                 │
│ AI 生成的 2-3   │
│ 句日常概述...    │
│                 │
│ 📊 统计          │
│ ┌─────┬─────┐   │
│ │👟    │💻    │   │
│ │8,230 │4.2h  │   │  ← 点击弹出底部 sheet 显示详情
│ │步数   │编码   │   │
│ ├─────┼─────┤   │
│ │💰    │📱    │   │
│ │¥35   │2.1h  │   │
│ │消费   │屏幕   │   │
│ ├─────┼─────┤   │
│ │🔔    │🛌    │   │
│ │47条  │6.5h  │   │
│ │通知   │睡眠   │   │
│ └─────┴─────┘   │
│                 │
│ 💡 洞察          │
│ ⚠️ 步数↓        │
│ 🎉 编码↑        │
└─────────────────┘
```

#### 活动 (TimelineScreen — 重新启用)

```
┌─────────────────┐
│ [快照 | 全部]     │  ← SegmentedButton
│                 │
│ 09:00           │
│ 🌅 通勤中...     │
│ [12 条事件 ▸]   │  ← 点击展开
│                 │
│ 10:00           │
│ 💻 写代码...     │
│ [8 条事件 ▸]    │
│                 │
│ (滚动加载更多)   │  ← 分页
└─────────────────┘
```

#### 总结 (SummaryScreen)

```
┌─────────────────┐
│ [日 | 周 | 月]   │  ← 切换
│                 │
│ # 2026-06-15    │
│                 │
│ 今天你从9点...   │
│ (完整 Markdown)  │
└─────────────────┘
```

### 3.3 分页逻辑

```
ViewModel:
  - _activityBlocks: List<TimelineBlock>  // 已加载的块
  - _activityCursor: String?              // 下一页游标
  - _activityLoading: Boolean             // 加载中
  - _snapshotOnly: Boolean                // 快照/全部切换
  - loadMore()                            // 加载下一页
  - refresh()                             // 重置并重新加载
```

### 3.4 文件

| 文件 | 改动 |
|------|------|
| `navigation/NavGraph.kt` | 恢复 4 tab，路由 `activity` |
| `ui/screens/HomeScreen.kt` | AI 概览替换旧 AI Summary 卡片，统计卡片可点击 |
| `ui/screens/TimelineScreen.kt` | 重写：快照/全部切换 + 分页 + 可折叠事件 |
| `ui/screens/SummaryScreen.kt` | 新增日/周/月切换 |
| `viewmodel/MainViewModel.kt` | 分页加载逻辑、AI 概览请求 |

---

## 4. 实现顺序

| 阶段 | 内容 | 文件 |
|------|------|------|
| **1. 后端** | 事件分页 + AI 概览接口 | `server/main.py` |
| **2. 后端** | 部署 | `deploy/deploy.sh` |
| **3. 桌面** | 快照切换 + 分页加载 + AI 概览 | `web/*` |
| **4. Android** | 4 tab + 分页 + 快照切换 + AI 概览 + 日周月切换 | `NavGraph`, `HomeScreen`, `TimelineScreen`, `SummaryScreen`, `MainViewModel` |

---

## 5. API 一览

| 方法 | 路径 | 说明 | 变更 |
|------|------|------|------|
| GET | `/events/{user_id}` | 事件分页查询 | ✅ 新增 cursor 分页 |
| GET | `/overview/{user_id}` | AI 概览 | ✅ 新增 |
| GET | `/stats/{user_id}` | 统计数据 | 不变 |
| POST | `/summary/{user_id}/{date}` | 日终总结 | 不变（UI 移除按钮） |
| GET | `/ping` | 健康检查 | 不变 |
