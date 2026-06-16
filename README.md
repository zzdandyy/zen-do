# Zendo

A passive personal data engine. Phone and computer capture your behavior automatically. AI stitches the pieces into a daily picture.

**你活你的，它记它的。**

## Architecture

```
Android App ──── WSS ──── Cloud Server ──── WSS ──── Desktop Agent
 (29 event types)       (relay + AI)              (14 event types)
                      ┌──────┼──────┐
                 SQLite DB  DeepSeek AI  Browser Extension
```

## Data Coverage

### 📱 Phone (Android)
| Category | Events | Description |
|----------|--------|-------------|
| Device State | boot, shutdown, screen_on/off, unlock, battery, power, brightness, dnd | Device lifecycle and settings |
| Network | wifi connected/disconnected, bluetooth connected/disconnected/scan, headphone plug/unplug | Connectivity changes |
| Body & Environment | steps, activity type, GPS position, ambient light/pressure | Physical activity and surroundings |
| Interactions | foreground app, notifications, media playback, clipboard, NFC | What you do on the phone |
| Communication | calls (in/out/missed), SMS (sent/received) | Phone and text |
| Content | screenshots, camera photos, voice recordings | What you create |
| System | app installed/removed/updated, calendar changes, contact changes | System events |

### 💻 Computer (Desktop Agent)
| Category | Events | Description |
|----------|--------|-------------|
| Work | app foreground, file edits, shell commands, git commits/branches | Coding and productivity |
| Browser | page visits, idle state | Web activity (Chrome/Firefox extension) |
| System | lock/unlock, WiFi SSID, CPU/RAM, Bluetooth devices, USB devices, media playback | Desktop environment |

### 🤖 AI Analysis — Three-Layer Pipeline

Layer 1: **Hourly Stats** — Every hour at :01, raw events → noise filter → 1 AI call → structured JSON (`ai.stats.hourly`). LLM extracts consumption items from notifications and produces narrative + patterns. Python computes hourly/cumulative stats, git commits, browser visits, notification grading. Previous 1-2 hourly blocks included as context.

Layer 2: **Daily Summary** — At 12:05 noon (preliminary) and 00:01 midnight (final), reads all `ai.stats.hourly` blocks + raw event timeline → two concurrent AI calls: pure Markdown narrative + structured JSON with overview, insights, and LLM-detected sleep periods (`ai.summary.daily`).

Layer 3: **Weekly / Monthly** — Monday 00:05 and 1st 00:10, read daily summaries → AI → trend reports (`ai.summary.weekly`, `ai.summary.monthly`).

| Event Type | Frequency | Content |
|-----------|-----------|---------|
| `ai.stats.hourly` | Every hour :01 | Narrative + stats + git/notifications/consumption/patterns |
| `ai.summary.daily` | 12:05 + 00:01 daily | Overview + insights[] + summary (Markdown) + stats{} + sleep_periods[] |
| `ai.summary.weekly` | Monday 00:05 | Weekly trends, highlights, comparisons |
| `ai.summary.monthly` | 1st 00:10 | Monthly aggregation from weekly summaries |
| `ai.parsed` | Real-time | Voice/text → todos, consumptions, notes, commands |

## Requirements

- Python 3.11+
- Android 8+ (API 26)
- DeepSeek API key (Anthropic-compatible endpoint)
- macOS or Linux for desktop agent

## Quick Start

```bash
make install      # Install Python deps
make run-server   # Start server on :8765
make run-agent    # Start desktop agent (tray icon + web UI :19199)
make test         # Run all tests
```

## Project Structure

```
zendo/
├── server/                    FastAPI WebSocket server + AI pipeline
│   ├── main.py                FastAPI entry, WS handler, REST API, lifespan
│   ├── hub.py                 Device pair connection hub
│   ├── store.py               SQLite event store (aiosqlite, WAL mode)
│   ├── scheduler.py           Cron scheduler (every_interval + every_day)
│   ├── pipeline.py            Daily/weekly/monthly AI summary generation
│   ├── preprocessor.py        Noise filter (5-min bucket dedup, 10 event types)
│   ├── stats.py               Event aggregation (steps, coding, spending, screen)
│   ├── summary_store.py       LRU cache for AI summaries with DB fallback
│   └── ai/
│       ├── client.py          DeepSeek LLM client (Anthropic-compatible API)
│       ├── hourly.py          Hourly AI stats: event→text (40+ types) + LLM call
│       ├── voice_parser.py    Voice transcript → structured data
│       └── utils.py           Timezone helpers (UTC+8), raw_data parser
├── desktop-agent/             Desktop background agent
│   ├── main.py                Agent orchestrator
│   ├── ws_client.py           WebSocket client + offline queue
│   ├── http_server.py         Hook receiver + web UI server (:19199)
│   ├── file_watcher.py        File edit tracking (watchdog + .gitignore filter)
│   ├── system_watcher.py      Screen lock/unlock detection
│   ├── activity_monitor.py    Active window tracking (app + title + duration)
│   ├── clipboard_monitor.py   Clipboard text copy detection
│   ├── system_monitor.py      WiFi, CPU/RAM, Bluetooth, USB, audio playback
│   ├── installer.py           Git hooks + shell hook installer
│   ├── tray.py                System tray icon with status + menu
│   └── web/                   Web UI (timeline + summary SPA)
├── browser-extension/         Chrome/Firefox MV3 extension
│   ├── background.js          Tab visit + idle tracking
│   └── manifest.json
├── android/                   Android app (Kotlin + Jetpack Compose)
│   └── app/src/main/java/com/zendo/app/
│       ├── collectors/        18 event collectors (see table above)
│       ├── service/           ForegroundService, NotificationListener
│       ├── data/              Room DB, WebSocket client, Event model
│       ├── viewmodel/         MainViewModel
│       ├── ui/                HomeScreen (今日), TimelineScreen (活动), SummaryScreen (总结), SettingsScreen
│       ├── navigation/        NavGraph (bottom tab bar)
│       └── config/            AppConfig (server URL + user ID)
├── docs/                      UI design docs + current state snapshot
├── deploy/                    Docker + nginx deploy scripts
├── Makefile
└── CLAUDE.md
```

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| WS | `/ws/{user_id}/{device_type}` | Device WebSocket (mobile/desktop) |
| GET | `/ping` | Health check |
| GET | `/events/{user_id}?limit=&cursor=&type=` | Cursor-paginated events, optional type filter |
| GET | `/events/{user_id}/hour?date=&hour=` | Raw events for a specific Beijing hour |
| GET | `/hourly/{user_id}?date=` | All `ai.stats.hourly` blocks for a date |
| GET | `/stats/{user_id}?period=&date=` | Aggregated stats (today uses hourly cache) |
| GET | `/overview/{user_id}?date=` | [Compat] Overview text + stat cards from daily cache |
| GET | `/summary/{user_id}/{period}?date=` | Cached summary (daily/weekly/monthly) |
| POST | `/summary/{user_id}/{period}/{date}` | Trigger summary generation |
| POST | `/summary/{user_id}/{date}` | [Backward compat] Trigger daily summary |
| POST | `/parse-voice/{user_id}?event_id=` | Trigger voice parsing |
| POST | `/audio/{user_id}` | Upload audio file from Android |
| POST | `:19199/event` | Desktop agent hook/browser receiver |

## UI Design

Three-column dashboard (desktop) / 4-tab navigation (Android). Lucide SVG icons, glassmorphism, dark mode, cursor pagination, AI overview with clickable stat cards. See `docs/ui-3.0-design.md` for full technical spec.

## Deployment

```bash
bash deploy/deploy.sh    # Build Docker image, restart container, reload nginx
```

The deploy script:
1. Builds the Docker image from `server/`
2. Replaces the `zen-do-server` container
3. Installs nginx configs and reloads
4. Runs a health check against the production URL

**Data persistence**: The SQLite database lives in a named Docker volume `zen-do-data`, mounted at `/data` inside the container. Container restarts/replacements don't affect data. The volume source is at `/var/lib/docker/volumes/zen-do-data/_data/zendo.db`.

**Where everything runs:**
| Component | Location | Notes |
|-----------|----------|-------|
| Server (FastAPI) | Docker on `yuyuyu.uno` | Port 8765 internal, nginx reverse proxy |
| nginx | Docker, `nginx-web` container | SSL via Let's Encrypt, routes in `deploy/nginx/` |
| SQLite DB | Docker volume `zen-do-data` | `/data/zendo.db`, single-file, WAL mode |
| Desktop Agent | User's local machine | `make run-agent`, serves Web UI at :19199 |
| Android App | User's phone | APK installed via `./gradlew assembleDebug` |
| Browser Extension | User's browser | Sideloaded MV3 extension |

### Production URLs

| Protocol | URL |
|----------|-----|
| REST API | `https://yuyuyu.uno/zen-do/api/` |
| WebSocket | `wss://yuyuyu.uno/ws/{user_id}/{device_type}` |
| Health | `https://yuyuyu.uno/zen-do/api/ping` |

## Configuration

All endpoints connect to the same server. One config per platform:

| Platform | Config | Dev | Production |
|----------|--------|-----|------------|
| Server | `server/config.yaml` + env | `:8765` | `:8765` (Docker) |
| Desktop | `desktop-agent/agent.yaml` | `ws://localhost:8765` | `wss://yuyuyu.uno` |
| Android | `AppConfig.kt` | `ws://10.0.2.2:8765` | `wss://yuyuyu.uno` |

### Server config.yaml

```yaml
host: "0.0.0.0"
port: 8765
db_path: "/data/zendo.db"         # Inside Docker: /data → zen-do-data volume
user_id: "default"
ai:
  api_key: "sk-..."                # DeepSeek API key
  base_url: "https://api.deepseek.com/anthropic"
```

Env overrides (take precedence over config.yaml): `ZENDO_HOST`, `ZENDO_PORT`, `ZENDO_DB_PATH`, `ZENDO_USER_ID`, `ANTHROPIC_API_KEY`.

### Desktop agent.yaml

```yaml
server_url: "wss://yuyuyu.uno"
user_id: "default"
watch_paths:                      # Directories to watch for file edits
  - "~/code"
  - "~/projects"
git_scan_paths:                   # Directories to scan for git hooks
  - "~/code"
  - "~/projects"
```

## Permissions Required (Android)

**Auto-granted on launch:** Location, Activity Recognition, Bluetooth, Phone, SMS, Microphone, Notifications.

**Must enable manually in Settings:**
- Usage Stats access (Settings → Security → Usage access)
- Notification access (Settings → Special access → Notification access)

On first launch, grant all requested permissions. Battery optimization should be set to "No restrictions" for reliable background collection.
