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
- `server/scheduler.py` — Cron scheduler (every_interval + every_day)
- `server/stats.py` — Event aggregation: steps, coding, spending, screen, top apps. Sleep detection moved to daily AI overview
- `server/preprocessor.py` — Noise filter (5-min bucket dedup for 10 event types), stats computation
- `server/pipeline.py` — Daily/weekly/monthly AI summary generation
- `server/ai/hourly.py` — Hourly AI stats: event→text formatting (`_format_event()` handles 40+ event types), LLM call, JSON output
- `server/ai/client.py` — DeepSeek LLM client (Anthropic-compatible API, single model)
- `server/ai/voice_parser.py` — Transcript → todos/consumptions/commands/notes
- `server/summary_store.py` — LRU cache for AI summaries with DB fallback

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

Three-layer AI pipeline:
  every hour :01 → _hourly_job() → generate_hourly_stats()
    Raw events → noise filter → 1 AI call → ai.stats.hourly
    LLM outputs: narrative, patterns, consumption_items (extracted from notifications)
    Python computes: hourly/cumulative stats, git commits, browser visits, notification grading
    Includes previous 1-2 hourly blocks as context (sliding window)

  daily 12:05 & 00:01 → _daily_job()
    Reads all ai.stats.hourly blocks + raw event timeline
    Two concurrent AI calls:
      1. call_llm() → pure Markdown narrative (DAILY_SUMMARY_PROMPT)
      2. call_llm_json() → structured {overview, insights, sleep_periods} (DAILY_OVERVIEW_PROMPT)
    Noon generates preliminary; midnight overwrites with complete day
    Sleep detection: daily overview LLM identifies sleep/nap from event timeline
    Output: {overview, insights, summary, stats, sleep_periods}

  weekly 0:05 (Monday-gated) → _weekly_job()
    Reads daily summaries → AI call → ai.summary.weekly

  monthly 0:10 (1st-gated) → _monthly_job()
    Reads weekly summaries → AI call → ai.summary.monthly
```

## REST API

| Method | Path | Notes |
|--------|------|-------|
| GET | `/events/{user_id}?limit=50&cursor=` | Cursor pagination, returns `next_cursor` |
| GET | `/events/{user_id}/hour?date=&hour=` | Raw events for a specific Beijing hour |
| GET | `/hourly/{user_id}?date=` | All ai.stats.hourly blocks for a date (narrative + stats + events) |
| GET | `/stats/{user_id}?period=today` | Aggregated stats (reads hourly cache for today, compute for past) |
| GET | `/overview/{user_id}?date=` | [Compat] Delegates to daily summary cache, returns text + cards |
| GET | `/summary/{user_id}/{period}?date=` | Cached summary (daily/weekly/monthly). Never calls AI on demand |
| POST | `/summary/{user_id}/{period}/{date}` | Manually trigger summary generation for any period |
| POST | `/summary/{user_id}/{date}` | [Backward compat] Trigger daily summary |
| POST | `/parse-voice/{user_id}?event_id=` | Trigger voice parsing |
| POST | `/audio/{user_id}` | Upload audio file from Android |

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

**Work (7)**
| Event Type | Source | Data Fields |
|-----------|--------|-------------|
| `desktop.file.edit` | FileWatcher | period, files[], count |
| `desktop.app.foreground` | ActivityMonitor | app_name, window_title, duration_s, ide_project, ide_name |
| `desktop.git.commit` | git hook | repo, branch, message, diff_stat |
| `desktop.git.merge` | git hook | repo, branch, message, diff_stat |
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

### 🤖 AI Generated (5)
| Event Type | Source | Data Fields |
|-----------|--------|-------------|
| `ai.stats.hourly` | hourly.py | date, hour, window, narrative, hourly{}, cumulative{}, top_apps[], git_commits[], important_notifications[], browser_visits[], consumption_items[], patterns[] |
| `ai.summary.daily` | pipeline.py | date, period, overview, insights[], summary, stats{} |
| `ai.summary.weekly` | pipeline.py | date, period, overview, insights[], summary |
| `ai.summary.monthly` | pipeline.py | date, period, overview, insights[], summary |
| `ai.parsed` | voice_parser + text | result_type (consumption/todo/note/command), data{} |

## Development Workflow

**Always work locally first, deploy once verified.** The Makefile has everything needed — no need to `docker exec`.

```bash
# 1. Copy production DB locally (if you need real data)
cp /var/lib/docker/volumes/zen-do-data/_data/zendo.db data/
rm -f data/zendo.db-wal data/zendo.db-shm
sqlite3 data/zendo.db "PRAGMA wal_checkpoint(TRUNCATE);"

# 2. Run server locally
make run-server  # → :8765, uses data/zendo.db

# 3. Regenerate hourly blocks for debugging
PYTHONPATH=. python3 scripts/gen_hourly.py <date> <start_hour> <end_hour>

# 4. Delete an hourly block (if regenerating with fixed code)
#    Stop server first (it holds WAL lock), then:
sqlite3 data/zendo.db "DELETE FROM events WHERE user_id='default' AND event_type='ai.stats.hourly' AND json_extract(raw_data, '$.date')='YYYY-MM-DD' AND json_extract(raw_data, '$.hour')=N;"

# 5. Deploy
make deploy
```

**Key paths:**
- Local DB: `data/zendo.db` (configured in `server/config.yaml`)
- Production DB (Docker volume): `/var/lib/docker/volumes/zen-do-data/_data/zendo.db`
- Hourly regeneration script: `scripts/gen_hourly.py` (takes date, start_hour, end_hour)

**Hourly job dedup:** `_hourly_job` skips if `ai.stats.hourly` already exists for that hour. To regenerate, delete the old block first.

**Scheduler timezone:** All `every_day(hour=...)` calls use Beijing time (UTC+8). Before 2026-06-16 the scheduler used UTC `datetime.now()`, causing daily/weekly/monthly to fire 8 hours late.

**Sleep detection:**
- Sleep/nap detection is done by the daily overview LLM, not `compute_stats()`
- LLM identifies sleep from the raw event timeline: screen on/off, lock/unlock, steps, ambient light, desktop activity
- Overview endpoint reads sleep from daily summary cache; if no cache, shows 0
- Hourly compute_stats still computes sleep as context data, but it's not authoritative for the UI

## Deployment

Production server runs in Docker on yuyuyu.uno behind nginx reverse proxy (SSL via Let's Encrypt).

**For DB operations:** copy the volume's DB locally, work there, then copy back after `docker stop`.
```bash
cp /var/lib/docker/volumes/zen-do-data/_data/zendo.db data/prod.db
# ... work locally ...
docker stop zen-do-server
cp data/prod.db /var/lib/docker/volumes/zen-do-data/_data/zendo.db
rm -f /var/lib/docker/volumes/zen-do-data/_data/zendo.db-wal
docker start zen-do-server
```
Never `docker exec` / `docker cp` while the container is running — WAL locks cause silent failures.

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

All AI calls use `deepseek-v4-pro` model with `"thinking": {"type": "enabled", "budget_tokens": 2048}`. No max_tokens limit (unbounded output).

### Hourly Stats (`server/ai/hourly.py`)

**HOURLY_SYSTEM_PROMPT** — 1-2 sentence Chinese narrative per hour. Natural tone like Apple Health / Oura summaries. Structured JSON output: `{narrative, hourly, cumulative, top_apps, git_commits, important_notifications, consumption_items, patterns}`.

**Input**: Raw signal events (text-formatted via `_format_event()`) + previous 1-2 hourly blocks as context.

### Daily Report (`server/pipeline.py`) — Two AI calls, shared data

Daily uses two separate AI calls with the same data prompt (hourly blocks + raw event timeline):

1. **`DAILY_SUMMARY_PROMPT`** → `call_llm()` → pure Markdown. Story-driven daily narrative with emoji section headers and bold time markers. No JSON wrapping — AI focuses on writing quality.

2. **`DAILY_OVERVIEW_PROMPT`** → `call_llm_json()` → `{overview, insights}`. Structured extraction for the overview card + insight cards in the UI.

**Data prompt** (`_build_daily_data_prompt`): hourly narratives + raw event timeline (filtered to signal types: git, browser, foreground, lock/unlock, screen, steps, etc.) + cumulative stats + detected patterns.

### Weekly / Monthly (`server/pipeline.py`)

Read daily summary text. Single AI call each, JSON output `{overview, insights, summary}`.

## Key Design Decisions

- Three-layer AI pipeline: hourly (raw events → structured JSON + consumption) → daily (hourly blocks + raw event timeline → Markdown + JSON + sleep) → weekly/monthly (daily text → trend report)
- All times Beijing time (UTC+8)
- Sleep detection: daily overview LLM identifies sleep/nap from raw event timeline (screen, lock, steps, light, desktop activity). 30min minimum for nap, 4h minimum for sleep.
- Consumption extraction: hourly LLM extracts from notification text. No more regex pre-extraction or flash LLM call.
- Daily summary: two concurrent AI calls — pure Markdown narrative + structured overview JSON. Generated twice: 12:05 noon (preliminary) and 00:01 midnight (final, overwrites noon).
- Hourly job generates for the PREVIOUS hour (`target_hour = (now.hour - 1) % 24`) with 5s buffer
- Scheduler uses Beijing time; daily runs at 00:01 & 12:05 BJ, weekly at 00:05 BJ (Monday-gated), monthly at 00:10 BJ (1st-gated)

## Config

| Platform | Config file | Key | Dev default | Production |
|----------|-------------|-----|-------------|------------|
| Server | `server/config.yaml` + env | `ZENDO_PORT` etc. | `8765` | `8765` |
| Desktop | `desktop-agent/agent.yaml` | `server_url` | `ws://localhost:8765` | `wss://yuyuyu.uno` |
| Android | `android/.../config/AppConfig.kt` | `SERVER_URL` | `ws://10.0.2.2:8765` | `wss://yuyuyu.uno` |

Server reads `server/config.yaml` (gitignored). All keys overridable via `ZENDO_*` env vars. AI key set via `ANTHROPIC_API_KEY` env var or `ai.api_key` in config.
