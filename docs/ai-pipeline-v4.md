# Zendo AI 数据分析管线 v4.0

> **核心原则**：Python 只做压缩和计数（它能做对的事）。LLM 做状态推演、语义标注、事件关联（Python 做不了的事）。把数据分层，不是过滤。

---

## 1. 数据分层

看了一天真实数据库后的结论：没有"同一秒重复上报"。冗余来自传感器上报频率远超行为分析需要的粒度。

### 第一层：高频传感器（Python 压缩，LLM 不需要看原始数据）

| 类型 | 今天 | 上报频率 | 冗余模式 |
|------|------|---------|---------|
| `desktop.system.stats` | 1224 | ~18 秒一次 | CPU 22-77% 之间乱跳，内存稳在 56% |
| `android.sensor.steps` | 105 | 走路时 ~5 秒一次，每次 +10 步 | 中间值纯线性递增 |
| `android.device.battery` | 92 | 充电时 ~10 秒一次，每次 +1% | 线性爬升 |
| `android.sensor.ambient` | 56 | ~5 分钟一次 | 连续相同值常见 |
| `android.device.brightness` | 96 | 自动亮度频繁振荡 | 在 9-34 之间来回跳 |

→ Python 压缩成：`avg / max / min / delta`，LLM 只看到一行摘要。

### 第二层：状态切换（原样保留）

| 类型 | 今天 | 说明 |
|------|------|------|
| `desktop.app.foreground` | 440 | Code→Termius→Chrome，每个带 duration_s |
| `android.usage.foreground` | 41 | 手机端前台切换 |
| `desktop.browser.idle` | 82 | active↔idle，连续快速切换可合并 |
| 屏幕/锁屏/解锁 | ~100 | 状态分界核心信号 |

→ 原样传给 LLM，每条一行结构化文本。

### 第三层：人类产生的内容（一个都不碰）

| 类型 | 今天 |
|------|------|
| `android.notification.posted` | 131 |
| `desktop.clipboard.copy` | 55 |
| `desktop.browser.visit` | 30 |
| `desktop.git.commit/merge` | 14 |
| `desktop.file.edit` | 27 |
| `desktop.shell.command` | — |
| `mobile.voice` | — |

→ 原样传给 LLM。通知标题+正文、Git message、URL、命令原文，全保留。

### 第四层：环境感知（低频，全保留）

WiFi 连接/断开、蓝牙设备、USB 设备、通话、短信、位置等。频率低，不需要压缩。

---

## 2. 整体数据流

```
原始事件
  │
  ├─ 第一层 5 种传感器 → Python 压缩成一行摘要
  ├─ 其余所有事件 → 原样通过（结构化文本）
  │
  ▼
┌──────────────────────────────────────────────┐
│  Sense Maker LLM (一次调用)                    │
│                                               │
│  输入:                                          │
│  · Python 压缩的传感器摘要                       │
│  · 全部结构化事件（未筛选、未切分、未翻译中文）      │
│  · Python 机械统计（仅供参考）                    │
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
│  并行 Fan-out (2-3 个 LLM)                     │
│  asyncio.gather(                               │
│    Overview LLM,                               │
│    Insights LLM,                               │
│    Markdown 日报 LLM                            │
│  )                                             │
└──────────────────────────────────────────────┘
```

---

## 3. Python 输入给 LLM 的格式

```
## 传感器摘要（Python 压缩）
· 电脑 CPU: avg 40%, peak 77%, 内存: 56%
· 步数差值: ~830（基于 cumulative_steps 字段差值，传感器重启可能导致不连续）
· 电量: 37% → 55%，充电中
· 环境光: 1.5 ~ 82 lux
· 屏幕亮度: 9% ~ 34%（自动调节）

## 事件时间线

08:00:05 | 屏幕打开
08:00:06 | 解锁
08:00:21 | android.usage.foreground | 时钟 | prev_duration: 1350s
08:01:58 | 通知 | 短信 | "短信"正在运行
08:05:00 | 通知 | 时钟 | 8:05 上午闹钟正在响铃
08:05:05 | 通知 | 小米云服务 | 6039个照片和视频同步失败
08:09:52 | 通知 | 招商银行 | 招商银行
08:15:11 | 通知 | 哔哩哔哩 | 收获一个新的赞
08:15:14 | android.usage.foreground | 电话 | prev_duration: 30s
08:16:14 | android.usage.foreground | 微信 | prev_duration: 60s
08:20:14 | android.usage.foreground | 豆瓣 | prev_duration: 120s
08:22:14 | android.usage.foreground | 桌面 | prev_duration: 90s
08:33:55 | 通知 | 浏览器 | 男子应聘司机给公司买了辆奥迪
08:33:56 | 通知 | 米家 | 米家
08:34:02 | 通知 | 网易云音乐 | Proud
08:35:37 | 通知 | QQ音乐 | 《星辰与共》
...

04:22:01 | desktop.app.foreground | Zendo Agent | 6.0s
04:34:17 | desktop.app.foreground | Google Chrome | 6.0s
04:34:19 | desktop.app.foreground | Code | 2.0s
04:34:29 | desktop.app.foreground | Google Chrome | 10.3s
04:35:01 | desktop.app.foreground | Code | 32.2s
04:35:11 | desktop.app.foreground | Termius | 10.1s
04:35:47 | desktop.app.foreground | Termius | 32.1s
04:36:46 | desktop.app.foreground | Code | 58.6s
...
04:47:33 | desktop.browser.visit | Google Chrome | 34.1s
04:52:50 | desktop.app.foreground | Termius | 59.0s
04:55:20 | desktop.browser.visit | Google Chrome | 149.4s
...
```

→ 不翻译中文，不筛选重要性，不切分。LLM 自己读。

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
    {"ts": "04:35-04:55", "event": "Code + Termius 交替使用，可能在做部署调试"}
  ]
}
```

---

## 6. Fan-out 并行

基于 Sense Maker 的 State Timeline + Python 的累计统计，并行生成：

- **Overview**: 2-3 句中文概述，第三人称客观
- **Insights**: 结构化洞察 `[{type, level, title, detail}]`，硬基准（休息<6h→warning，编码>90min→praise）
- **Markdown 日报**: 完整日报，三个板块（全局指标表 / 阶段状态重构 / 系统关联分析）

---

## 7. 文件变更

### 新建
| 文件 | 说明 |
|------|------|
| `server/compressor.py` | 高频传感器压缩（第一层 5 种类型） |
| `server/ai/sense_maker.py` | Sense Maker LLM |

### 重写
| 文件 | 变更 |
|------|------|
| `server/pipeline.py` | 重写 daily 路径，保留 weekly/monthly |

### 修改
| 文件 | 变更 |
|------|------|
| `server/main.py` | 调度器改为 5 节点，删 `_hourly_job`，改 `/overview`、`/stats`，删 `/hourly` |
| `desktop-agent/web/assets/app.js` | 去 hourly 依赖 |
| `CLAUDE.md` | 更新架构文档 |

### 删除
| 文件 | 原因 |
|------|------|
| `server/ai/hourly.py` | 不再需要 |
| `server/preprocessor.py` | 噪音过滤器不再需要 |
| `scripts/gen_hourly.py` | 不再需要 |

---

## 8. 迁移策略

1. **compressor + sense_maker 先落地**，与旧 hourly 管线并行
2. **手动触发**新管线验证质量
3. **调度器切换**
4. **前端切换**
5. **清理**旧文件

每步可回滚。
