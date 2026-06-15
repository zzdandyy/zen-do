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

### 🤖 AI Analysis
| Feature | Frequency | Description |
|---------|-----------|-------------|
| AI Overview | On-demand | 2-3 sentence daily overview with structured stat cards |
| Interval Summary | Every 1 hour | Short activity snapshot for each hour block |
| Daily Summary | Midnight | Full Markdown daily report with timeline narrative |
| Weekly Summary | Monday 00:05 | Weekly trends, highlights, comparisons |
| Monthly Summary | 1st 00:10 | Monthly aggregation from weekly summaries |
| Insights | After daily summary | 2-5 actionable observations with suggestions |
| Voice Parsing | Real-time | Extracts todos, consumptions, notes, commands from voice |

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
│   ├── main.py                Entry point, WS handler, REST API
│   ├── hub.py                 Device pair connection manager
│   ├── store.py               SQLite event store (aiosqlite, WAL)
│   ├── scheduler.py           Cron scheduler (daily + interval)
│   └── ai/
│       ├── client.py          DeepSeek LLM client (Anthropic-compatible API)
│       ├── summarizer.py      Event → human-readable summary (40+ event types)
│       └── voice_parser.py    Voice transcript → structured data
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
| GET | `/events/{user_id}?limit=50&cursor=` | Cursor-paginated events |
| GET | `/overview/{user_id}?date=` | AI-generated daily overview + stat cards |
| GET | `/stats/{user_id}?period=&with_insights=` | Aggregated statistics |
| POST | `/summary/{user_id}/{date}` | Trigger daily summary (YYYY-MM-DD) |
| POST | `/parse-voice/{user_id}` | Trigger voice parsing |
| POST | `/audio/{user_id}` | Upload audio file |
| POST | `:19199/event` | Desktop agent hook/browser receiver |

## UI Design

Three-column dashboard (desktop) / 4-tab navigation (Android). Lucide SVG icons, glassmorphism, dark mode, cursor pagination, AI overview with clickable stat cards. See `docs/ui-3.0-design.md` for full technical spec.

## Deployment

```bash
bash deploy/deploy.sh    # or: make deploy
```

Builds Docker image, starts container on `:8765`, installs nginx configs.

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
| Server | `server/config.yaml` + env | `:8765` | `:8765` |
| Desktop | `desktop-agent/agent.yaml` | `ws://localhost:8765` | `wss://yuyuyu.uno` |
| Android | `AppConfig.kt` | `ws://10.0.2.2:8765` | `wss://yuyuyu.uno` |

### Server config.yaml

```yaml
host: "0.0.0.0"
port: 8765
db_path: "/data/zendo.db"
user_id: "default"
ai:
  api_key: "sk-..."              # DeepSeek API key
  base_url: "https://api.deepseek.com/anthropic"
```

Env overrides: `ZENDO_HOST`, `ZENDO_PORT`, `ZENDO_DB_PATH`, `ZENDO_USER_ID`, `ANTHROPIC_API_KEY`.

### Desktop agent.yaml

```yaml
server_url: "wss://yuyuyu.uno"
user_id: "default"
watch_paths:                    # Directories to watch for file edits (~/.gitignore honored)
  - "~/code"
  - "~/projects"
git_scan_paths:                 # Directories to scan for git repo hooks
  - "~/code"
  - "~/projects"
```

## Permissions Required (Android)

**Auto-granted on launch:** Location, Activity Recognition, Bluetooth, Phone, SMS, Microphone, Notifications.

**Must enable manually in Settings:**
- Usage Stats access (Settings → Security → Usage access)
- Notification access (Settings → Special access → Notification access)

On first launch, grant all requested permissions. Battery optimization should be set to "No restrictions" for reliable background collection.
