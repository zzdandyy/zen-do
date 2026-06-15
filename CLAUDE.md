# CLAUDE.md — Zendo Project Instructions

## Project Context

Zendo is a passive personal data engine spanning phone (Android) and computer. It captures behavior automatically — phone senses body behavior, computer senses work behavior — and AI stitches fragments into a coherent daily picture.

Three endpoints: **Android App** (event collection + timeline) ↔ **Cloud Server** (WebSocket relay + AI processing + SQLite) ↔ **Desktop Agent** (event collection + command execution).

## Tech Stack

- **Server**: Python 3.11+, FastAPI, websockets, aiosqlite, httpx
- **Desktop Agent**: Python 3.11+, aiohttp, pystray, watchdog, aiosqlite
- **Android**: Kotlin, Jetpack Compose, OkHttp WebSocket, Room
- **Database**: SQLite (WAL mode), single-file, one user
- **AI**: DeepSeek via Anthropic-compatible API (`https://api.deepseek.com/anthropic`)

## Development Principles

- **Python 3.11+** — use `StrEnum`, `X | None` syntax freely
- **asyncio everywhere** — no synchronous I/O in server or agent
- **Events are the only data unit** — everything is an event row, `raw_data` is JSON
- **Single user first** — no multi-tenancy until it's needed
- **Server is a dumb pipe + smart brain** — relay is simple, AI is where intelligence lives
- **DeepSeek thinking must be disabled** — API calls include `"thinking": {"type": "disabled"}` or DeepSeek returns thinking blocks instead of text
- **Android collectors silently fail without permissions** — each collector catches SecurityException on start() if its runtime permission is missing. MainActivity requests all standard runtime permissions on launch; Usage Stats and Notification Listener must be enabled in system Settings

## Commands

```bash
make install       # Install all Python deps
make run-server    # Start server on :8765
make run-agent     # Start desktop agent (tray + web UI :19199)
make test          # Run all tests
make test-ai       # AI pipeline only (mock if no API key)
make setup-hooks   # Install git + shell hooks
make build         # Build all distributables → dist/  (= ./build.sh)
make build-agent   # Package desktop agent as macOS .app
make release       # Build + deploy server in one step
bash deploy/deploy.sh  # Deploy server to production (Docker + nginx)
cd android && ./gradlew assembleDebug  # Build Android APK alone
```

## Key Files

### Server
- `server/main.py` — FastAPI entry point, WS handler, REST API, lifespan (scheduler setup)
- `server/hub.py` — WebSocket device pair connection hub
- `server/store.py` — SQLite event store (WAL mode, aiosqlite)
- `server/scheduler.py` — Cron scheduler (daily + interval + hourly tasks)
- `server/ai/client.py` — DeepSeek LLM client (Anthropic-compatible API, 2 models)
- `server/stats.py` — Event aggregation: steps, coding minutes, spending, screen time, sleep, top apps, etc.
- `server/ai/summarizer.py` — Event→markdown summary (`_format_events_for_prompt()` handles 40+ event types)
- `server/ai/voice_parser.py` — Transcript → todos/consumptions/commands/notes
- `server/ai/insights.py` — Compare today vs yesterday stats, generate 2-5 observations

### Desktop Agent
- `desktop-agent/main.py` — Agent orchestrator, wires all monitors
- `desktop-agent/ws_client.py` — WebSocket client + offline queue
- `desktop-agent/http_server.py` — Hook receiver + browser extension receiver + web UI server (:19199)
- `desktop-agent/file_watcher.py` — File edit tracking (watchdog + .gitignore parsing + built-in ignore list)
- `desktop-agent/system_watcher.py` — Screen lock/unlock detection (macOS Quartz + Linux logind)
- `desktop-agent/activity_monitor.py` — Active window tracking (app name + window title + duration)
- `desktop-agent/clipboard_monitor.py` — Clipboard text copy detection (pbpaste/xclip polling)
- `desktop-agent/system_monitor.py` — WiFi SSID, CPU/RAM, Bluetooth devices, USB devices, media playback
- `desktop-agent/installer.py` — Git hooks (post-commit/post-checkout/post-merge) + shell command hook
- `desktop-agent/tray.py` — System tray icon with "Z" logo, connected/disconnected status, Open/Edit/Quit menu
- `desktop-agent/config.py` — Pydantic config model with defaults
- `desktop-agent/web/` — Web UI SPA: three-column dashboard (daily summary 40% / activity timeline 35% / overview+insights 25%)
  - Lucide SVG icons via CDN (no build step), glassmorphism topbar, dark mode via `prefers-color-scheme`
  - Snapshot/All toggle, cursor-paginated timeline, AI overview with clickable stat cards
  - Manual summary trigger button

### Browser Extension
- `browser-extension/background.js` — Tab visit + idle tracking, sends to desktop agent :19199
- `browser-extension/manifest.json` — MV3, Chrome + Firefox support

### Android
- `android/.../config/AppConfig.kt` — Server URL + user ID config
- `android/.../MainActivity.kt` — Activity entry point + runtime permission requests
- `android/.../service/ForegroundService.kt` — Foreground service, registers all 18 collectors
- `android/.../service/NotificationListener.kt` — Notification listener service
- `android/.../collectors/` — 18 event collectors (see Event Catalog below)
- `android/.../ui/screens/` — HomeScreen (今日: AI overview + cards + insights), TimelineScreen (活动: snapshot/all toggle + pagination + expandable blocks), SummaryScreen (总结: day/week/month tabs), SettingsScreen, VoiceOverlay
- `android/.../navigation/NavGraph.kt` — Bottom nav: 今日 / 活动 / 总结 / 设置

## Server Data Flow

```
Device WS → hub.connect() → receive loop:
  EVENT        → store.insert() → ACK → (if voice/text: spawn ai parse)
  COMMAND      → store.insert() → relay to desktop
  COMMAND_RESULT → store.insert() → relay to mobile
  HEARTBEAT    → ACK

Scheduler:
  every 1h    → _interval_summary_job() → generate_interval_summary()
  daily 0:00  → _daily_summary_job() → generate_daily_summary()
  daily 0:05  → _weekly_summary_job() → generate_weekly_summary() (Monday-gated)
  daily 0:10  → _monthly_summary_job() → generate_monthly_summary() (1st-gated)
```

## REST API

| Method | Path | Notes |
|--------|------|-------|
| GET | `/events/{user_id}?limit=50&cursor=` | Cursor pagination, returns `next_cursor` |
| GET | `/overview/{user_id}?date=` | AI overview text + structured stat cards (semantic icon IDs) |
| GET | `/stats/{user_id}?period=&with_insights=` | Aggregated stats with optional AI insights |
| POST | `/summary/{user_id}/{date}` | Trigger daily summary generation |
| POST | `/parse-voice/{user_id}` | Trigger voice parsing |

## Complete Event Catalog

### 📱 Android (29 event types)

**Device State (10)**
| Event Type | Collector | Data Fields |
|-----------|-----------|-------------|
| `android.device.boot` | DeviceState | boot_time_ms |
| `android.device.shutdown` | DeviceState | — |
| `android.device.screen_on` | DeviceState | — |
| `android.device.screen_off` | DeviceState | — |
| `android.device.unlock` | DeviceState | — |
| `android.device.battery` | DeviceState | level, charging, charger_type, temperature_celsius, health |
| `android.device.power_connected` | DeviceState | — |
| `android.device.power_disconnected` | DeviceState | — |
| `android.device.brightness` | SystemSettings | level, max, auto |
| `android.device.dnd_changed` | SystemSettings | mode (all/priority/none/alarms) |

**Network (8)**
| Event Type | Collector | Data Fields |
|-----------|-----------|-------------|
| `android.network.wifi_connected` | Network | ssid, bssid |
| `android.network.wifi_disconnected` | Network | — |
| `android.network.bluetooth_connected` | Network | device_name, device_type, device_mac |
| `android.network.bluetooth_disconnected` | Network | device_name |
| `android.network.headphone_plug` | Network | type, has_mic |
| `android.network.headphone_unplug` | Network | type, has_mic |
| `android.bluetooth.scan` | Bluetooth | device_count, devices[] (name, address, rssi, type) |
| `android.nfc.tag` | NFC | tag_id, technology, tech_list, ndef_records |

**Sensors & Location (4)**
| Event Type | Collector | Data Fields |
|-----------|-----------|-------------|
| `android.sensor.steps` | Step | cumulative_steps |
| `android.sensor.activity` | Activity | type, confidence, duration_since_last_s |
| `android.sensor.ambient` | Ambient | light_lux, pressure_hpa |
| `android.location.position` | Location | lat, lng, accuracy_m, altitude_m, speed_mps, bearing, provider, is_moving |

**Interactions (5)**
| Event Type | Collector | Data Fields |
|-----------|-----------|-------------|
| `android.usage.foreground` | UsageStats | package_name, app_name, category, previous_package, previous_duration_s |
| `android.notification.posted` | Notification | package_name, app_name, title, text, category, channel_id |
| `android.notification.removed` | Notification | package_name, key |
| `android.media.playback` | MediaSession | package_name, title, state, position_ms |
| `android.clipboard.copy` | Clipboard | length, text_preview |

**Communication (2)**
| Event Type | Collector | Data Fields |
|-----------|-----------|-------------|
| `android.telephony.call` | Telephony | type, number, contact_name, duration_s |
| `android.telephony.sms` | SMS | type, address, contact_name, body, date_ms |

**Content (3)**
| Event Type | Collector | Data Fields |
|-----------|-----------|-------------|
| `android.media.screenshot` | MediaStore | file_name, relative_path, date_added, width, height, size_bytes |
| `android.media.camera_photo` | MediaStore | file_name, relative_path, date_added, width, height, size_bytes |
| `mobile.voice` | Voice | duration_s, audio_url, transcript, format, sample_rate_hz |

**System (3)**
| Event Type | Collector | Data Fields |
|-----------|-----------|-------------|
| `android.app.installed` | AppInstall | package_name |
| `android.app.removed` | AppInstall | package_name |
| `android.app.updated` | AppInstall | package_name |
| `android.calendar.changed` | Calendar | uri |
| `android.contacts.changed` | Contacts | uri |

### 💻 Desktop (14 event types)

**Work (6)**
| Event Type | Source | Data Fields |
|-----------|--------|-------------|
| `desktop.file.edit` | FileWatcher | period, files[], count |
| `desktop.app.foreground` | ActivityMonitor | app_name, window_title, duration_s |
| `desktop.git.commit` | git hook | repo, branch, message |
| `desktop.git.branch` | git hook | repo, from_branch, to_branch |
| `desktop.shell.command` | shell hook | cmd, cwd, ts |
| `desktop.clipboard.copy` | ClipboardMonitor | length, text_preview |

**Browser (2)**
| Event Type | Source | Data Fields |
|-----------|--------|-------------|
| `desktop.browser.visit` | browser extension | url, title, duration_ms |
| `desktop.browser.idle` | browser extension | state (active/idle/locked) |

**System (6)**
| Event Type | Source | Data Fields |
|-----------|--------|-------------|
| `desktop.system.lock` | SystemWatcher | locked |
| `desktop.system.unlock` | SystemWatcher | locked |
| `desktop.system.stats` | SystemMonitor | cpu_percent, memory_percent |
| `desktop.network.wifi_connected` | SystemMonitor | ssid |
| `desktop.network.wifi_disconnected` | SystemMonitor | — |
| `desktop.bluetooth.devices` | SystemMonitor | devices[], device_count |
| `desktop.usb.devices` | SystemMonitor | devices[], device_count |
| `desktop.media.playback` | SystemMonitor | source, title, artist, position_s |

### 🤖 AI Generated (3)
| Event Type | Source | Data Fields |
|-----------|--------|-------------|
| `ai.summary.daily` | summarizer | date, summary, event_count |
| `ai.summary.interval` | summarizer | window_start, window_end, summary, event_count |
| `ai.parsed` | voice_parser + text | result_type (consumption/todo/note/command), data{} |

## Deployment

Production server runs in Docker on yuyuyu.uno behind nginx reverse proxy (SSL via Let's Encrypt).

**Production URLs:**
- REST API: `https://yuyuyu.uno/zen-do/api/{path}`
- WebSocket: `wss://yuyuyu.uno/ws/{user_id}/{device_type}`
- Health: `https://yuyuyu.uno/zen-do/api/ping`

**Key paths (on server):**
- Nginx locations: `/root/docker-apps/nginx/conf.d/locations/zen-do.*.conf`
- Repo deploy configs: `deploy/nginx/zen-do.api.conf`, `deploy/nginx/zen-do.ws.conf`
- Docker volume `zen-do-data` mounted at `/data` for SQLite persistence
- API key: `server/config.yaml` (gitignored) key `ai.api_key`, or `ANTHROPIC_API_KEY` env var

**Env vars take precedence over config.yaml keys.** All `ZENDO_*` env vars override corresponding config fields.

## AI Prompt Design

### Summarizer (`server/ai/summarizer.py`)

1. **SYSTEM_PROMPT** (daily summary) — Explains user is a commuting programmer, lists all 40+ event types in 10 categories, teaches temporal reasoning (commute/work/lunch/after-work patterns), instructs cross-device correlation (phone + desktop events together), and requests timeline narrative output.

2. **INTERVAL_SYSTEM_PROMPT** (1h snapshot) — Shorter, time-aware, focuses on 1-2 sentence activity summary per hour block.

3. **WEEKLY_SYSTEM_PROMPT** — Aggregates 7 daily summaries into a weekly trend report.

4. **MONTHLY_SYSTEM_PROMPT** — Aggregates weekly summaries into a monthly overview.

5. **`_format_events_for_prompt()`** — Converts each event row to a human-readable Chinese line with local time prefix (UTC+8). Battery values are multiplied by 100. Unknown types fall through to raw JSON.

### Insights (`server/ai/insights.py`)
Generates 2-5 actionable observations by comparing today's stats with yesterday's. Each insight has type (health/work/consumption/anomaly/achievement), level (info/warning/praise), title, detail, and optional suggestion.

### Overview (`server/main.py` — `get_overview`)
Calls FAST_MODEL with today's vs yesterday's stats to produce a 2-3 sentence warm Chinese overview. Returns structured stat cards with comparison data. Falls back to cards-only if no API key.

Key design decisions:
- Prompts include user context (programmer, commutes) so AI understands behavioral patterns
- Timestamps converted to Beijing time (UTC+8) before reaching AI
- System prompt explicitly tells AI to extract consumption from payment-app notifications
- Voice/text/overview use fast model (deepseek-v4-flash), summaries use pro model (deepseek-v4-pro)
- DeepSeek thinking must be disabled via `"thinking": {"type": "disabled"}`

## Config

| Platform | Config file | Key | Dev default | Production |
|----------|-------------|-----|-------------|------------|
| Server | `server/config.yaml` + env | `ZENDO_PORT` etc. | `8765` | `8765` |
| Desktop | `desktop-agent/agent.yaml` | `server_url` | `ws://localhost:8765` | `wss://yuyuyu.uno` |
| Android | `android/.../config/AppConfig.kt` | `SERVER_URL` | `ws://10.0.2.2:8765` | `wss://yuyuyu.uno` |

Server reads `server/config.yaml` (gitignored). All keys overridable via `ZENDO_*` env vars. AI key set via `ANTHROPIC_API_KEY` env var or `ai.api_key` in config.
