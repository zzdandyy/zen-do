# Zendo 前端 & App 改版设计技术方案

## Context

当前两端的 UI 都是「冷色调暗色 + 硬核开发者监控面板」风格，不符合「个人生活日记」的产品定位。后端刚加完了 stats 聚合 API、AI 洞察、周报/月报生成，前端需要配套改版。

## 设计方向：暖色纸质日记

**灵感参考**：线性/Notion 的干净排版 + DayOne/Flo 的温暖感。

| 维度 | 旧 | 新 |
|------|----|----|
| 背景 | #0A0A0F 暗黑 | #FBF7F0 米白奶油 |
| 卡片 | 深灰平面 | 白色 + 微阴影 + 暖棕描边 |
| 强调色 | 蓝/紫/青（冷） | 琥珀/暖橙/棕（暖） |
| 字体 | Inter（无衬线） | 中文保留系统字体，数时用等宽 |
| 图标 | Emoji | 保留 emoji（轻量），加适当装饰性插画 |
| 层次 | 扁平 | 三层：背景 → 卡片 → 卡片内信息 |

## 两端的布局差异

### 移动端（App）
- **底部 Tab**：今日 / 时间线 / 设置（3 个）
- 今日页 = 主屏，纵向滚动
- Tab 切换有淡入淡出动画

### 桌面端（Web）
- **左右分栏**：左侧固定 380px（快照+AI+洞察卡片），右侧滚动时间线
- 左侧始终可见，右侧自由滚动
- 响应式：窄屏时自动切回单栏

## 今日首页布局（两端共用逻辑）

```
┌─ 日期行 ─────────────────────────────┐
│  6月15日 · 星期一                      │
├─ 统计快照（横向滚动 / 2×3 grid）───────│
│  👟 步数    💻 编码   💰 消费         │
│  3,200 步  6.5 小时  ¥48            │
│  📱 屏幕    🔔 通知   🛌 睡眠         │
│  2.3 小时  12 条    6.2 小时         │
├─ AI 叙事卡片（最醒目）─────────────────│
│  "今天你 8:20 起床，通勤 25 分钟到公司" │
│  暖色底 + 左边彩色竖线标记              │
├─ 洞察/提醒列表 ────────────────────────│
│  ⚠️ 比昨天少走 2500 步                │
│  🎉 编码比昨天多 2 小时               │
│  ☕ 连续坐 3 小时了                    │
└───────────────────────────────────────┘
```

## 配色方案

### 暖色调色板

| 角色 | 色值 | 用途 |
|------|------|------|
| 背景 | #FBF7F0 | 主页面背景（奶油米白） |
| 卡片 | #FFFFFF | 卡片/面板背景 |
| 卡片 hover | #F5F0E8 | 卡片悬停 |
| 分隔线 | #E8E0D5 | 柔和边框 |
| 主文字 | #3D3226 | 正文（暖深棕） |
| 次文字 | #8C7B6B | 标签/注释 |
| 弱文字 | #B8A99A | 时间戳/占位 |
| 强调-琥珀 | #D4873A | 主按钮、链接 |
| 强调-棕 | #964B1E | 强调文字、tag |
| AI 标记 | #7C5CBF | AI 生成内容（保留紫色区分 AI） |
| 成功绿 | #5D8A5E | 完成/健康 |
| 警告橙 | #E08B4A | 提醒/警告 |
| 危险红 | #C4544E | 错误/异常 |

### 桌面端 CSS 暗色（保留作为备选）
系统跟随系统偏好自动切换。暗色版用暖灰底 (#2C2824) 替代之前的冷黑底。

## 卡片设计

所有数据卡片统一样式：
- 白色底 + `box-shadow: 0 1px 3px rgba(61,50,38,0.08)` + 圆角 12px
- 内边距 16-20px
- 左边缘 3px 彩色竖线表示类型（步数=绿、编码=琥珀、消费=橙、AI=紫）
- hover 时阴影加深 `0 2px 8px rgba(61,50,38,0.12)`
- 骨架屏同样形状 + shimmer

## 技术方案

### 桌面端 Web UI
- **不引入框架**，保持 vanilla HTML/CSS/JS
- CSS 改造：
  - 全部 CSS 变量替换（旧暗色 → 新暖色）
  - 新增左右分栏布局（`grid-template-columns: 380px 1fr`）
  - 添加 `@media (prefers-color-scheme: dark)` 暗色支持
  - 添加过渡动画：卡片淡入 (`@keyframes cardEnter`)、页面切换 (`view-transition` 或手动 fadeIn)
- JS 改造：
  - 新增 `loadStats()` 调用 `/stats/{user_id}?period=today&with_insights=true`
  - 渲染快照卡片（纯 JS 模板，不依赖框架）
  - 渲染洞察列表
  - 日期切换时自动刷新快照 + AI 总结
  - 左右栏响应式：`matchMedia` 检测宽度，< 768px 变回单栏

### Android App
- **主题层**：
  - 新增 `WarmLightColorScheme`（自定义暖色）
  - `ZendoTheme` 支持 `isDarkTheme` 参数，默认跟随系统
  - 删除未使用的颜色（`CommandOrange`、`GitGreen`）
- **主页重组**：
  - 新建 `HomeScreen.kt` — 今日快照 + AI 总结 + 洞察
  - 保留 `TimelineScreen.kt` — 事件时间线（加卡片式改造）
  - 保留 `SummaryScreen.kt` — AI 完整总结
  - 保留 `SettingsScreen.kt` — 加返回按钮
- **导航改造**：
  - 改用 `Scaffold` + `NavigationBar` 底部 Tab
  - 3 个 Tab：今日 (Home)、时间线 (Timeline)、设置 (Settings)
  - `NavHost` 添加 `slideInHorizontally` / `slideOutHorizontally` 过渡动画
- **组件改造**：
  - `EventCard` → 白色卡片 + 阴影 + 彩色左边线 + Material Icons（替换 emoji）
  - 语音浮层 → 加 `AnimatedVisibility` 淡入淡出
  - 时间线 → 卡片间加 `animateItemPlacement`
  - 加 `pullRefresh` 下拉刷新
- **ViewModel** 扩展：
  - 新增 `stats: StateFlow<Stats?>` + `loadStats(period)`
  - 新增 `insights: StateFlow<List<Insight>>`

## 实施顺序

| 阶段 | 内容 | 文件 |
|------|------|------|
| 1 | 桌面端 CSS 暖色主题 + 分栏布局 | `style.css`, `index.html` |
| 2 | 桌面端 JS 快照 + 洞察渲染 | `app.js` |
| 3 | Android 暖色主题 + 新 HomeScreen | `Color.kt`, `Theme.kt`, `HomeScreen.kt` |
| 4 | Android 底部导航 + 动画 | `NavGraph.kt`, `MainScreen.kt` |
| 5 | Android EventCard 卡片化 | `EventCard.kt`, `TimelineScreen.kt` |
| 6 | 暗色模式 + 两端响应式 | 多文件 |

## 验证方式

1. `make run-agent` 启动桌面端，打开 `http://localhost:19199` 看效果
2. Android `./gradlew assembleDebug` 安装到手机
3. 检查 stats API 数据是否正常展示
4. 对比改造前后的视觉差异
