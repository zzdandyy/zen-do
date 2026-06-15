# Zendo 潜在问题清单

> 从数据库排查和代码分析中逐步发现的问题，逐条讨论逐条解决。
> 
> 状态说明：✅ 已修复 | 🔧 设备端待修 | 👀 观察/低优

---

## 后端已修复（本次）

### ✅ 15. 自动睡眠检测

**修复：** `stats.py` 新增 `_detect_idle_periods()`，滑动窗口检测所有 screen_off→screen_on 间隙。>2h = sleep，10min-2h = nap，<10min = ignore。环境光和步数作为置信度辅助。去掉所有硬编码时间窗口。输出 `idle_segments` 供 preprocessor 直接使用。

### ✅ 16. Pipeline 中通知内容丢失

**修复：** 新建 `hourly.py::_format_event()` 从 summarizer.py 迁移事件→文本逻辑。每条通知完整送入 AI prompt（标题+文本共 200 字）。AI 在小时统计中提取 `important_notifications` 和 `consumption_items`。日报告读小时块自然看到通知内容。

### ✅ 17. summarizer.py / insights.py 死代码

**修复：** 已删除两个文件。事件格式化逻辑迁移到 `hourly.py::_format_event()`。insights 由日报 AI 统一生成。

### ✅ 18. 噪声过滤扩展

**修复：** `preprocessor.py` 新增 4 种过滤：
- `dnd_changed`：仅 mode 真正变化时保留
- `notification.removed`：5 分钟桶去重
- `browser.idle`：5 分钟桶去重
- `clipboard.copy`：同内容 5 分钟合并

### ✅ 19. 睡眠检测硬编码 0-6 点

**修复：** 同 #15，`_detect_sleep` 和 `_detect_naps` 两个硬编码函数已删除，替换为通用 `_detect_idle_periods()`。

### ✅ 20. `_extract_significant` 遗漏高价值事件

**修复：** 不再需要。`hourly.py` 的 AI prompt 包含所有事件类型的完整文本。AI 从通知中自行提取消费、闹钟、天气等。

### ✅ 21. Preprocessor 状态泄漏 bug

**修复：** `_clear_buckets()` 移至 `process()` 开头（Stage 1 之前），一行修复。

### ✅ 6. `ai.summary.interval` 废弃

**修复：** `ai.summary.interval` 不再生成，被 `ai.stats.hourly` 替代。旧的 5 条 interval 事件保留在 DB。

---

## 设备端待修（Android / Desktop Agent）

### ✅ 3. `desktop.app.foreground` 完全无数据

**修复：** 改进 `activity_monitor.py` Linux 路径——用 `xprop WM_CLASS` 获取真实 app 名，不再返回 "Linux App"。代码逻辑本无问题，需在桌面机器运行 agent。

### ✅ 4. `android.sensor.activity` 完全无数据

**修复：** `ActivityCollector.kt` — PendingIntent 目标 `ActivityReceiver` 原来为空（onReceive 空实现），实际逻辑在另一个 receiver 中但永远收不到广播。已将逻辑移入 `ActivityReceiver.onReceive()`。

### ✅ 5. `desktop.shell.command` 完全无数据

**确认：** Shell hook 代码和 `/event` 端点正确。运行 `make setup-hooks` 安装到 `~/.zshrc` 即可。

### ✅ 1. 步数采样频率过高

**修复：** `StepCollector.kt` — 移除高频 `onSensorChanged` 实时监听，改为每 5 分钟定期快照，步数变化 < 50 步不上报。从 266 条/天降低到 ~20 条/天。

### ✅ 2. GPS 位置采集严重不足

**修复：** `LocationCollector.kt` — 新增每 10 分钟 `lastLocation` 轮询 fallback。即使 FusedLocationProvider 因静止不触发回调，也能通过轮询拿到位置。

### ✅ 10. DND 重复上报

**修复：** `SystemSettingsCollector.kt` — 加 5 分钟冷却（`lastDndTime` >= 300s），即使系统 filter 抖动也不会重复上报。后端 preprocessor 也有兜底去重。

### 👀 11. 环境光亮屏密集时断档

传感器在屏幕关闭时可能被硬件暂停，这是设备限制。后端滑动窗口睡眠检测不再单独依赖环境光，影响已降低。

### ✅ 12. 1 秒亮屏误触

**修复：** `DeviceStateCollector.kt` — `screen_on` 事件延迟发送。如果 3 秒内收到 `screen_off` 且中间没有 `USER_PRESENT`（解锁），则两者都不上报。

### 🔧 13. 微信支付通知合并导致消费明细丢失

Android NotificationListener 只能拿到 group summary 而非子通知。短期：银行通知（招行）不受合并影响，可作备选数据源。长期需要研究 `getActiveNotifications()`。

### 👀 22. 其余低触发事件

NFC、蓝牙、耳机、通话、截图等可能确实无触发场景，观察即可。

---

## 低优 / 观察

### 👀 7. 周/月总结验证

Scheduler 已配置，待运行验证是否正常生成。

### 👀 8. user_id 硬编码

多用户时处理，当前不碰。

### 👀 9. `desktop.git.merge` 不在事件目录

更新 CLAUDE.md 文档。

### 👀 14. 闹钟仅以通知形式存在

当前通知文本已足够识别。有需求再做 ContentObserver。
