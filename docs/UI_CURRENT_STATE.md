# Zendo UI 现状文档

> 编写时间：2026-06-15，基于 commit `733fa76` (v3.0)

## 1. 整体架构

| | Desktop Web UI | Android |
|---|---|---|
| 技术栈 | 纯 HTML/CSS/JS，零构建 | Kotlin + Jetpack Compose + Material 3 |
| 入口 | `desktop-agent/web/index.html` | `NavGraph.kt` → 4 tabs |
| 样式 | 单文件 `style.css` (~590 行) | `Color.kt` + `Theme.kt` + 各 Screen 内联样式 |
| 图标 | emoji 字符串 | Material Icons + 部分 emoji |
| 运行时 | Python aiohttp serve 静态文件 | Gradle 构建 APK |

Desktop Web UI 三栏无路由，Android 4 tab 导航。两端各自实现，没有共享组件或设计 token。

---

## 2. 配色系统

两端用同一套暖色调调色板，但实现方式不同。

### 2.1 Desktop — CSS Variables

```css
/* desktop-agent/web/assets/style.css */
:root {
  --bg-page:         #FBF7F0;   /* 暖米白背景 */
  --bg-card:         #FFFFFF;   /* 纯白卡片 */
  --bg-card-hover:   #F7F3EA;
  --bg-elevated:     #F0EBE2;   /* 略深背景（用于展开区） */
  --border-subtle:   #E8E0D5;   /* 卡片细边框 */
  --border-strong:   #D4C9B8;
  --text-primary:    #3D3226;   /* 深棕主文字 */
  --text-secondary:  #8C7B6B;   /* 棕灰次文字 */
  --text-muted:      #B8A99A;   /* 淡棕弱化文字 */
  --amber:           #D4873A;   /* 主色调 — 选中/强调 */
  --brown:           #964B1E;
  --purple:          #7C5CBF;   /* AI 相关 */
  --green:           #5D8A5E;
  --orange:          #E08B4A;
  --red:             #C4544E;
  --cyan:            #4A9EA8;
  --blue:            #6B8EB5;
  --radius-sm: 8px;
  --radius-md: 14px;
  --radius-lg: 20px;
  --shadow-sm: 0 1px 2px rgba(61,50,38,.04);
  --shadow-md: 0 2px 12px rgba(61,50,38,.06);
  --shadow-lg: 0 4px 24px rgba(61,50,38,.10);
}
```

### 2.2 Android — Compose Color Constants

```kotlin
// android/.../ui/theme/Color.kt
val PageBg = Color(0xFFFBF7F0)       // 同 --bg-page
val CardBg = Color(0xFFFFFFFF)        // 同 --bg-card
val Elevated = Color(0xFFF0EBE2)      // 同 --bg-elevated
val BorderSubtle = Color(0xFFE8E0D5)  // 同 --border-subtle
val TextPrimary = Color(0xFF3D3226)
val TextSecondary = Color(0xFF8C7B6B)
val TextMuted = Color(0xFFB8A99A)
val Amber = Color(0xFFD4873A)
// ... 其余同上

// 暗色模式
val DarkBg = Color(0xFF2C2824)
val DarkCard = Color(0xFF383430)
val DarkBorder = Color(0xFF524C46)
val DarkTextPrimary = Color(0xFFEBE5DB)
```

### 2.3 配色问题

- 卡片全是纯白 `#FFFFFF` + 细灰边框 `#E8E0D5`，与米白背景 `#FBF7F0` 对比度很低，卡片"糊"在背景上
- 阴影太微弱（`rgba(61,50,38,.04)` 几乎不可见），缺乏层次感
- 亮色（amber/purple/green）只用在线条和文字上，不作为卡片底色，整体感觉"没颜色"
- 没有渐变、没有毛玻璃、没有半透明——所有颜色都是纯色

---

## 3. 卡片模式（整个 UI 的核心组件）

两端的卡片几乎完全一样的结构：白底 + 细灰边框 + 小圆角 + 零阴影。

### 3.1 Desktop CSS

```css
/* 统计卡片 */
.stat-card {
  background: var(--bg-card);          /* #FFFFFF */
  border: 1px solid var(--border-subtle); /* 1px #E8E0D5 */
  border-radius: var(--radius-md);     /* 14px */
  padding: 14px 16px;
  transition: all var(--transition);   /* 180ms ease */
}
.stat-card:hover {
  box-shadow: var(--shadow-md);        /* 0 2px 12px rgba(61,50,38,.06) */
  transform: translateY(-1px);
}

/* 活动汇总卡片 */
.activity-summary-card {
  background: var(--bg-card);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  padding: 12px 16px;
  cursor: pointer;
}

/* 洞察卡片 — 唯一有色彩区分的卡片 */
.insight-card {
  padding: 12px;
  border-radius: var(--radius-md);
  background: var(--bg-card);
  border: 1px solid var(--border-subtle);
}
.insight-card.warning  { border-left: 3px solid var(--orange); }
.insight-card.praise  { border-left: 3px solid var(--green); }
.insight-card.anomaly { border-left: 3px solid var(--red); }
.insight-card.info    { border-left: 3px solid var(--blue); }
```

### 3.2 Android Compose

```kotlin
// 几乎每个 Card 都是这个模式：
Card(
    shape = RoundedCornerShape(10.dp),
    colors = CardDefaults.cardColors(containerColor = CardBg),
    border = androidx.compose.foundation.BorderStroke(1.dp, BorderSubtle),
    elevation = CardDefaults.cardElevation(defaultElevation = 0.dp),
) { /* content */ }

// 统计卡片 — 唯一的变化是点击时换 background + border 颜色
Card(
    modifier = modifier.clickable { onClick() },
    shape = RoundedCornerShape(10.dp),
    colors = CardDefaults.cardColors(
        containerColor = if (selected) Elevated else CardBg  // 选中换底色
    ),
    border = BorderStroke(
        1.dp, if (selected) Amber else BorderSubtle  // 选中换边框色
    ),
    elevation = CardDefaults.cardElevation(defaultElevation = 0.dp),
)

// AI 概览 / 洞察卡片 — 有紫色左边框
Card(
    modifier = Modifier
        .fillMaxWidth()
        .border(3.dp, AiPurple, RoundedCornerShape(
            topStart = 10.dp, bottomStart = 10.dp, topEnd = 0.dp, bottomEnd = 0.dp
        )),
    // ... + 同样的 CardBg + BorderSubtle
)
```

### 3.3 卡片问题

- 所有卡片都是同一套模板：白底 + 1px 灰边 + 0 阴影
- `elevation = 0.dp` 和 `--shadow-sm: rgba(61,50,38,.04)` 几乎看不到，卡片没有"浮"起来的感觉
- 只有 insight 卡片有彩条左边框，其他卡片没有色彩区分
- 统计卡片点击后只是换底色 + 换边框色，交互反馈弱

---

## 4. 排版与间距

### 4.1 字体

```css
/* Desktop */
body {
  font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
  font-size: 14px;       /* 全局正文 */
  line-height: 1.6;
}

/* 统计数字 */
.stat-value {
  font-size: 26px;
  font-weight: 700;
  letter-spacing: -0.5px;
}

/* 标签/辅助文字 */
.stat-label { font-size: 11px; }
.section-label { font-size: 11px; }
```

```kotlin
// Android — 使用 Material 3 默认排版
// 统计数字
Text(value, style = MaterialTheme.typography.headlineMedium.copy(
    fontWeight = FontWeight.Bold, fontSize = 20.sp  // 覆盖为 20sp
))

// 标签
Text(label, style = MaterialTheme.typography.bodySmall)  // 默认 ~12sp
```

### 4.2 间距

```css
/* Desktop 较为均匀但偏紧 */
.stat-card { padding: 14px 16px; }
.col-head { padding: 16px 20px 10px; }
.col-scroll { padding: 0 20px 24px; }
.columns { /* flex 比例 4 : 3.5 : 2.5 */ }
```

```kotlin
// Android 统一 16dp 外边距
Column(modifier = Modifier.padding(horizontal = 16.dp)) { ... }

// 卡片内 padding 12dp
Column(modifier = Modifier.padding(12.dp)) { ... }

// 卡片间距 8dp
Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) { ... }
```

### 4.3 排版问题

- 全局 14px 正文偏小，11px 标签更小——对可读性不友好
- 统计数字 20-26sp 和标签 11-12sp 之间差距过大，缺乏视觉层次过渡
- 所有卡片 padding 统一 12-16px，没有根据内容重要性区分
- 没有使用 font-weight 来建立信息层级——标题、正文、辅助文字之间的对比不够

---

## 5. 图标方案

这是两端最明显的差异点，也都是问题。

### 5.1 Desktop — 纯 emoji

```javascript
// desktop-agent/web/assets/app.js
const ICONS = {
    'android.device.battery': '🔋',
    'android.device.screen_on': '📱',
    'android.sensor.steps': '👟',
    'android.notification.posted': '💬',
    'desktop.file.edit': '📝',
    'desktop.app.foreground': '💻',
    'desktop.git.commit': '📌',
    'desktop.shell.command': '▸',
    'desktop.system.lock': '🔒',
    'desktop.browser.visit': '🌐',
    'ai.parsed': '🧠',
    // ... 30+ 个
};

// 页面标题也用 emoji
<span class="col-head-icon">✨</span>   // 每日总结标题
<span class="col-head-icon">🕐</span>   // 活动标题
<span class="col-head-icon">📊</span>   // 概览标题
```

### 5.2 Android — Material Icons + 部分 emoji

```kotlin
// 导航图标用 Material Icons
BottomNavTab("home", "今日", Icons.Default.Home)
BottomNavTab("activity", "活动", Icons.Default.List)
BottomNavTab("summary", "总结", Icons.Default.Star)
BottomNavTab("settings", "设置", Icons.Default.Settings)

// 统计卡片仍从服务器接收 emoji
data class OverviewCard(
    val icon: String,  // "👟", "💻", "💰", "🔔", "🛌" — 服务器返回 emoji
    ...
)

// 页面标题也混用 emoji
Text("✨", fontSize = 14.sp)  // HomeScreen AI 概览标题

// 洞察图标用 Material Icons
val levelIcon = when (insight.level) {
    "warning" -> Icons.Default.Warning
    "praise" -> Icons.Default.EmojiEvents
    "anomaly" -> Icons.Default.Error
    else -> Icons.Default.Lightbulb
}
```

### 5.3 服务端返回的 emoji

```python
# server/main.py — /overview 接口
cards = [
    {"key": "steps", "icon": "👟", ...},
    {"key": "coding_minutes", "icon": "💻", ...},
    {"key": "total_spent", "icon": "💰", ...},
    {"key": "screen_minutes", "icon": "📱", ...},
    {"key": "notification_count", "icon": "🔔", ...},
    {"key": "sleep_hours", "icon": "🛌", ...},
]
```

### 5.4 图标问题

- emoji 在不同平台（macOS/Windows/Linux/Android）渲染效果不同，不统一
- emoji 风格偏卡通，与"数据分析工具"的定位不一致
- 彩色 emoji 与暖棕色调色板冲突——五彩斑斓的图标混在土色调里
- Desktop 端连页面标题都用 emoji，整体观感极业余
- 没有统一的图标尺寸和间距规范——有的 13px、有的 14sp、有的 18sp

---

## 6. 具体页面截图（代码级描述）

### 6.1 Desktop — 三栏仪表盘

```
┌──────────────────────────────────────────────────────────────┐
│ Zendo                    6月15日 周一 ← →              ● 已连接 │  topbar: 48px高, border-bottom
├─────────────┬────────────────────┬───────────────────────────┤
│ ✨ 每日总结  │ 🕐 活动  [快照|全部] │ 📊 概览                    │  每个 col-head: 16px/20px/10px padding
│             │                    │                           │
│ [Markdown]  │  09:00             │  今天走了8,230步...         │  overview-text
│ 渲染的日终   │  🌅 通勤中          │                           │
│ 总结文本     │  [12条 ▸]          │  ┌─────┬─────┬─────┐      │  stats-grid: 2列
│             │                    │  │👟    │💻    │💰    │      │
│ [生成按钮]  │  10:00             │  │8,230 │4.2h  │¥35   │      │  stat-card: 白底1px边框
│             │  💻 写代码中        │  │步数↓  │编码↑  │消费   │      │
│             │  [8条 ▸]           │  └─────┴─────┴─────┘      │
│             │                    │  ┌─────┬─────┬─────┐      │
│             │                    │  │📱    │🔔    │🛌    │      │
│             │                    │  │2.1h  │47条  │6.5h  │      │
│             │                    │  │屏幕   │通知   │睡眠   │      │
│             │                    │  └─────┴─────┴─────┘      │
│             │                    │                           │
│             │  (滚动分页加载)     │  ─────────────            │
│             │                    │  💡 洞察                  │
│             │                    │  ⚠️ 步数下降              │
│             │                    │  🎉 编码时长增长          │
└─────────────┴────────────────────┴───────────────────────────┘
   flex: 4          flex: 3.5              flex: 2.5
```

### 6.2 Android — 今日 (HomeScreen)

```kotlin
// 垂直滚动列表布局
Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp)) {

    // 1) AI 概览卡片（紫色左边框）
    Card(/* CardBg + BorderSubtle + 左边贴 3dp AiPurple */) {
        Text("✨") + Text("今日概览")
        Text(overviewText)  // AI 生成的概述
    }

    // 2) 可点击统计卡片（2 行 × 3 列）
    Row(spacedBy = 8.dp) {  // 第一行
        OverviewStatCard("👟", "8,230", "步数")  // 点击展开详情
        OverviewStatCard("💻", "4.2h", "编码")
        OverviewStatCard("💰", "¥35", "消费")
    }
    Row(spacedBy = 8.dp) {  // 第二行
        OverviewStatCard("📱", "2.1h", "屏幕")
        OverviewStatCard("🔔", "47条", "通知")
        OverviewStatCard("🛌", "6.5h", "睡眠")
    }
    // selectedCard != null 时展开详情 sheet

    // 3) 洞察列表
    Text("洞察")
    InsightCard(insight)  // 左边框彩条
}
```

### 6.3 Android — 活动 (TimelineScreen)

```kotlin
// 顶部：快照/全部 切换
SegmentedButton("快照" | "全部")

// 时间轴列表（LazyColumn + 分页）
LazyColumn {
    // 每个 hour block:
    //   09:00
    //   interval summary 文本（如有）
    //   [▸ 查看 12 条原始事件]  ← 点击展开
    //   或直接显示原始事件行（无 summary 时）

    // 滚动到底部触发 loadMore()
}
```

### 6.4 Android — 总结 (SummaryScreen)

```kotlin
// 日/周/月 切换
SegmentedButton("日" | "周" | "月")

// 加载中 → CircularProgressIndicator
// 无数据 → Icon(Star) + "暂无总结" + 说明文字
// 有数据 → Markdown 渲染：
//   ## 标题 → 紫色 titleMedium
//   正文 → Card(Elevated) 内 Text
//   **粗体** → SpanStyle(fontWeight = Bold)
```

---

## 7. 具体 "古老感" 来源

### 7.1 视觉层次扁平
- 所有卡片同一个颜色（#FFFFFF），同一个边框（1px #E8E0D5），同一个圆角（10-14dp）
- 米白背景 + 纯白卡片 + 极淡阴影 → 卡片无法从背景中"抬起"
- 没有色彩差异化的表面（success/warning/info 只靠 3px 左边框区分）

### 7.2 emoji 图标
- 30+ 个 emoji 作为功能图标，风格不统一且偏卡通
- 服务端也硬编码了 emoji（`"icon": "👟"`），要改得前后端一起动
- Material Icons（Android 洞察、导航栏）相对好一些，但和 emoji 混用更不协调

### 7.3 间距和字号
- 14px 正文、11px 标签——偏小
- 20-26sp 统计数字旁边是 11-12sp 标签，大小反差过大
- 卡片内 padding 统一 12dp，缺乏节奏变化

### 7.4 缺乏现代细节
- 没有毛玻璃（backdrop-filter）
- 没有渐变
- 没有微妙的 border 光晕或 inset shadow
- 过渡动画只有简单的 hover 阴影 + translateY(-1px)
- Android 端 elevation 全是 0.dp

### 7.5 暗色模式
- Desktop 端完全没有暗色模式
- Android 端有暗色配色但不跟随 Material 3 dynamic color（只有手动 dark/light）

---

## 8. 关键文件索引

```
桌面端:
  desktop-agent/web/index.html           — 三栏结构，快照/全部切换按钮
  desktop-agent/web/assets/style.css     — 全部样式 (~590行)
  desktop-agent/web/assets/app.js        — 全部逻辑 (~650行)，含 emoji ICONS map
  desktop-agent/web/assets/favicon.png   — 浏览器图标

Android:
  android/.../navigation/NavGraph.kt     — 4 tab 导航，底部栏配置
  android/.../ui/theme/Color.kt          — 颜色常量（两端同值）
  android/.../ui/theme/Theme.kt          — Material 3 主题，亮/暗色配置
  android/.../ui/screens/HomeScreen.kt   — 今日页：AI 概览 + 统计卡片 + 洞察
  android/.../ui/screens/TimelineScreen.kt — 活动页：快照/全部 + 分页时间轴
  android/.../ui/screens/SummaryScreen.kt — 总结页：日/周/月 + Markdown 渲染
  android/.../ui/screens/SettingsScreen.kt — 设置页
  android/.../ui/components/EventCard.kt  — 事件行组件（彩色圆点 + 文字）
  android/.../viewmodel/MainViewModel.kt  — 全部状态和分页逻辑

服务端（图标源）:
  server/main.py                        — /overview 接口返回 emoji icon 的 cards
```

---

## 9. 改动的关键约束

1. **Desktop 必须保持纯 HTML/CSS/JS**，不能引入 React/Vue/Tailwind 构建链（PyInstaller 打包需要零构建）
2. **两端要统一视觉语言** — 颜色、圆角、阴影、图标风格一致
3. **图标方案需要统一** — 要么两端都换 SVG icon，要么至少做到风格一致
4. **服务端返回 `icon` 字段** — 如果不用 emoji，服务端 `/overview` 的 card icon 需要改成 icon name/identifier，由前端映射到实际图标
5. **暗色模式** — Desktop 端需要从零实现，Android 端已有基础
