# Zendo AI 数据分析管线 v4.0

> **核心原则**：从源头控制上报频率。服务器端 Python 只做计数，LLM 做状态推演、语义标注、事件关联。

---

## 1. 源头控制

看了数据库后的结论：没有"同一秒重复上报"。冗余来自传感器上报频率远超行为分析需要的粒度。与其服务器端压缩，不如直接从采集端控制。

### 需调整的采集器

| 采集器 | 文件 | 现在 | 改为 |
|--------|------|------|------|
| `desktop.system.stats` | `desktop-agent/system_monitor.py` | 每 18 秒一次 | 每 10 分钟一次，或 CPU 波动 >20% 时 |
| `android.sensor.steps` | Android `StepCollector` | 走路时每 5 秒一次 | 每 2-3 分钟，或变化 >50 步时 |
| `android.device.battery` | Android `DeviceState` | 充电时每 1% 一次 | 每 10%，或电源状态切换时 |
| `android.device.brightness` | Android `SystemSettings` | 自动亮度每次微调 | 变化 >20%，或每 10 分钟 |

调整后全天事件量从 ~2500 降到 ~500-800，服务器端不再需要任何前置压缩。

### 不需调整

- 状态切换类（foreground、锁屏、browser.idle）：现在频率就合理
- 人类内容类（通知、剪贴板、Git、浏览器访问等）：一个都不能少
- 环境感知类（WiFi、蓝牙、通话、位置等）：低频，本来就没问题

---

## 2. 数据流

```
原始事件（采集端已控制频率）
  │
  │  服务器端不做任何过滤、压缩、翻译
  │  只做机械计数（仅供参考）
  │
  ▼
┌──────────────────────────────────────────────┐
│  Sense Maker LLM (一次调用)                    │
│                                               │
│  输入:                                          │
│  · 完整事件时间线（结构化原文）                     │
│  · Python 机械统计（仅供参考）                    │
│  · 前一个快照的 State Timeline（增量模式）         │
│                                               │
│  任务:                                          │
│  · 自己找状态切换点                               │
│  · 给每个段贴 state_label                        │
│  · 找出数据间的关联                               │
│  · 指出哪些是关键事件                             │
│                                               │
│  输出: State Timeline + 关键事件                 │
└──────────────────────────────────────────────┘
  │
  ▼
┌──────────────────────────────────────────────┐
│  并行 Fan-out (3 个 LLM)                       │
│  asyncio.gather(                               │
│    Overview LLM   → 2-3 句中文概述             │
│    Insights LLM   → 结构化洞察 (JSON)           │
│    Markdown LLM   → 完整日报                    │
│  )                                             │
└──────────────────────────────────────────────┘
```

---

## 3. Python 输入给 LLM 的格式

```
## 机械统计（Python 计算，仅供参考）
步数差值 ~830（基于 cumulative_steps，传感器重启可能导致不连续）
通知总数 131 条
Git 提交 2 次

## 事件时间线

08:00:05 | 屏幕打开
08:00:06 | 解锁
08:00:21 | 前台 | 时钟 | 1350s
08:01:58 | 通知 | 短信 | "短信"正在运行
08:05:00 | 通知 | 时钟 | 8:05 闹钟正在响铃
08:05:05 | 通知 | 小米云服务 | 6039个照片和视频同步失败
08:09:52 | 通知 | 招商银行 | 招商银行
08:10:00 | CPU 52%, mem 56%
08:15:11 | 通知 | B站 | 收获一个新的赞
08:15:14 | 前台 | 电话 | 30s
08:20:00 | CPU 41%, mem 56%
08:20:14 | 前台 | 豆瓣 | 120s
08:22:14 | 前台 | 桌面 | 90s
08:33:55 | 通知 | 浏览器 | 男子应聘司机给公司买了辆奥迪
08:35:37 | 通知 | QQ音乐 | 《星辰与共》
08:40:00 | CPU 68%, mem 57%
09:00:00 | 步数 2625→3455 (+830) | 电量 37%→55% | 光 82 lux
...

04:22:01 | 前台 | Zendo Agent | 6.0s
04:34:17 | 前台 | Google Chrome | 6.0s
04:34:19 | 前台 | Code | 2.0s
04:35:01 | 前台 | Code | 32.2s
04:35:11 | 前台 | Termius | 10.1s
04:35:20 | CPU 45%, mem 56%
04:35:47 | 前台 | Termius | 32.1s
04:36:46 | 前台 | Code | 58.6s
04:45:00 | CPU 71%, mem 57%
04:47:33 | 浏览器 | Google Chrome | 34.1s
04:52:50 | 前台 | Termius | 59.0s
04:55:00 | CPU 40%, mem 56%
04:55:20 | 浏览器 | Google Chrome | 149.4s
...
```

→ 不翻译中文，不筛选重要性，不切分。传感器自然嵌入时间线。LLM 自己读。

---

## 4. 调度

| 时间 | 节点 | 类型 |
|------|------|------|
| 09:00 | 晨间快照 | snapshot，覆盖更新 |
| 12:00 | 上午快照 | snapshot，覆盖更新 |
| 16:00 | 下午快照 | snapshot，覆盖更新 |
| 21:00 | 晚间快照 | snapshot，覆盖更新 |
| 00:01 | 全天终稿 | daily_final，落盘存档（`ai.summary.daily`） |

周报/月报基于每日终稿，不变。

### 增量机制

每个快照节点只处理新增时段。Sense Maker 拿到前一个快照的 State Timeline + 新增时段的原始事件，只标注新段，Append 到已有 Timeline。

- 09:00：标注 00:00-09:00
- 12:00：标注 09:00-12:00，Append
- 16:00：标注 12:00-16:00，Append
- 21:00：标注 16:00-21:00，Append
- 00:01：标注 21:00-24:00，Append → 全天图谱完成

---

## 5. Sense Maker 输出

```json
{
  "state_timeline": [
    {
      "time_range": "00:00-06:19",
      "state_label": "深度睡眠",
      "evidence": ["无屏幕事件", "无步数变化", "环境光持续<10 lux"]
    },
    {
      "time_range": "06:19-08:30",
      "state_label": "晨间资讯浏览",
      "evidence": ["屏幕亮起", "B站/豆瓣/浏览器交替使用", "步数无变化"]
    },
    {
      "time_range": "08:30-09:04",
      "state_label": "通勤",
      "evidence": ["步数激增830", "充电断开", "网易云音乐后台播放"]
    }
  ],
  "key_events": [
    {"ts": "08:05", "event": "闹钟响了"},
    {"ts": "08:09", "event": "招商银行通知"},
    {"ts": "04:35-04:55", "event": "Code + Termius 交替切换，可能在做部署调试"}
  ]
}
```

---

## 6. Fan-out 并行

基于 Sense Maker 的 State Timeline + Python 的累计统计，并行生成：

- **Overview**: 2-3 句中文概述，第三人称客观，禁止跟用户对话
- **Insights**: 结构化洞察 `[{type, level, title, detail}]`，硬基准（休息<6h→warning，编码>90min→praise），禁止心理学词汇
- **Markdown 日报**: 完整日报，三个板块（全局指标表 / 阶段状态重构 / 系统关联分析）

---

## 7. 文件变更

### 新建
| 文件 | 说明 |
|------|------|
| `server/ai/sense_maker.py` | Sense Maker LLM |

### 重写
| 文件 | 变更 |
|------|------|
| `server/pipeline.py` | 重写 daily 路径，保留 weekly/monthly |

### 修改
| 文件 | 变更 |
|------|------|
| `server/main.py` | 调度器改为 5 节点，删 `_hourly_job`，改 `/overview`、`/stats`，删 `/hourly` |
| `desktop-agent/system_monitor.py` | `desktop.system.stats` 上报频率从 ~18s → ~10min 或 CPU 波动 >20% |
| Android `StepCollector` | 步数上报从每 5s → 每 2-3min 或变化 >50 步 |
| Android `DeviceState` | 电量上报从每 1% → 每 10% 或电源状态切换 |
| Android `SystemSettings` | 亮度上报从每次微调 → 变化 >20% 或每 10min |
| `desktop-agent/web/assets/app.js` | 去 hourly 依赖 |
| `CLAUDE.md` | 更新架构文档 |

### 删除
| 文件 | 原因 |
|------|------|
| `server/ai/hourly.py` | 不再需要 |
| `server/preprocessor.py` | 不再需要 |
| `scripts/gen_hourly.py` | 不再需要 |

---

## 8. 迁移策略

1. **调整采集端**：修改 4 个采集器上报频率（服务器端无需改动，新旧管线都能受益）
2. **实现 sense_maker + pipeline**：与旧 hourly 管线并行
3. **手动触发**新管线验证质量
4. **调度器切换**：5 节点替换 hourly
5. **前端切换**：去 hourly 依赖
6. **清理**：删除 hourly.py、preprocessor.py、gen_hourly.py

每步可回滚。
