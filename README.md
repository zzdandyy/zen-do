# Zendo

A passive personal data engine. Phone and computer capture your behavior automatically. AI stitches the pieces into a daily picture.

**你活你的，它记它的。**

## Architecture

```
Android App ──── WSS ──── Cloud Server ──── WSS ──── Desktop Agent
 (sensors)               (relay + AI)              (git/shell/files)
                       ┌──────┼──────┐
                  SQLite DB  DeepSeek AI  Browser Extension
```

## Requirements

- Python 3.11+
- Android 8+ (API 26) for mobile app
- DeepSeek API key (or Anthropic-compatible endpoint)

## Quick Start

```bash
make install      # Install Python deps
make run-server   # Start server on :8765
make run-agent    # Start desktop agent (tray icon + web UI :19199)
make test         # Run all tests
./build.sh        # Build all distributables (APK + .app + Docker image)
```

## Project Structure

```
zendo/
├── server/               FastAPI WebSocket server + AI pipeline
│   ├── main.py           Entry point, WS handler, REST API
│   ├── hub.py            Device pair connection manager
│   ├── store.py          SQLite event store (aiosqlite, WAL)
│   ├── scheduler.py      Daily summary at 22:00
│   └── ai/               Voice parser + daily summarizer (DeepSeek)
├── desktop-agent/        Desktop background agent
│   ├── main.py           Agent orchestrator
│   ├── ws_client.py      WebSocket client + offline queue
│   ├── http_server.py    Hook receiver + web UI server (:19199)
│   ├── file_watcher.py   File edit tracking (watchdog)
│   ├── system_watcher.py Screen lock/unlock detection
│   ├── installer.py      Git hooks + shell hook installer
│   ├── tray.py           System tray icon (pystray)
│   └── web/              Web UI (timeline + summary SPA)
├── browser-extension/    Chrome/Firefox MV3 extension
│   ├── background.js     Tab visit + idle tracking
│   └── manifest.json
├── android/              Android app (Kotlin + Jetpack Compose)
│   ├── app/src/main/java/com/zendo/app/
│   │   ├── collectors/   Event collectors (24 types)
│   │   ├── service/      ForegroundService, NotificationListener
│   │   ├── data/         Room DB, WebSocket client, repository
│   │   ├── viewmodel/    MainViewModel
│   │   ├── ui/           Timeline, Summary, Voice overlay, Settings
│   │   ├── navigation/   NavGraph
│   │   └── config/       AppConfig (server URL + user ID)
│   └── gradlew           Gradle wrapper
├── docs/                 PRD + Architecture + UI Design
├── test_*.py             Integration tests
├── Makefile
└── CLAUDE.md
```

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| WS | `/ws/{user_id}/{device_type}` | Device WebSocket (mobile/desktop) |
| GET | `/ping` | Health check |
| GET | `/events/{user_id}` | Query events |
| POST | `/summary/{user_id}/{date}` | Trigger daily summary |
| POST | `/parse-voice/{user_id}` | Trigger voice parsing |
| POST | `:19199/event` | Desktop agent hook receiver |

## Deployment

```bash
bash deploy/deploy.sh    # or: make deploy
```

Builds Docker image, starts container on `:8765`, and installs nginx configs for the existing reverse proxy.

### Production URLs

| Protocol | URL |
|----------|-----|
| REST API | `https://yuyuyu.uno/zen-do/api/` |
| WebSocket | `wss://yuyuyu.uno/ws/{user_id}/{device_type}` |
| Health | `https://yuyuyu.uno/zen-do/api/ping` |

## Configuration

All three endpoints connect to the same server. Each has one config file to switch between local dev and production.

```
┌─────────────────────────────────────────────────────────┐
│  Server          Desktop Agent        Android App       │
│  config.yaml     agent.yaml           AppConfig.kt     │
│  + ZENDO_* env   server_url: wss://..  SERVER_URL = .. │
│       │                │                     │          │
│       └────────────────┼─────────────────────┘          │
│                        │                                │
│               wss://yuyuyu.uno/ws/...                   │
└─────────────────────────────────────────────────────────┘
```

### Server (`server/config.yaml`)

All keys overridable by `ZENDO_*` env vars:

```yaml
host: "0.0.0.0"
port: 8765
db_path: "data/zendo.db"
user_id: "default"
```

| Env var | Overrides |
|---------|-----------|
| `ZENDO_HOST` | `host` |
| `ZENDO_PORT` | `port` |
| `ZENDO_DB_PATH` | `db_path` |
| `ZENDO_USER_ID` | `user_id` |
| `ANTHROPIC_API_KEY` | DeepSeek API key |

### Desktop Agent (`desktop-agent/agent.yaml`)

```yaml
server_url: "ws://localhost:8765"      # dev
# server_url: "wss://yuyuyu.uno"       # production
user_id: "default"
```

### Android App (`android/.../config/AppConfig.kt`)

```kotlin
object AppConfig {
    const val SERVER_URL = "wss://yuyuyu.uno"     // production
    // const val SERVER_URL = "ws://10.0.2.2:8765"  // dev (emulator)
    const val USER_ID = "default"
}
```

Build the APK:

```bash
./build.sh              # all platforms
cd android && ./gradlew assembleDebug    # APK only
# output: app/build/outputs/apk/debug/app-debug.apk
```

On first launch, grant the requested permissions (location, activity, bluetooth, phone, SMS, microphone, notifications) for full event collection. Usage Stats and Notification access must be enabled manually in Settings.

## Desktop App Packaging

```bash
make build-agent
# output: desktop-agent/dist/Zendo Agent.app
```

Uses PyInstaller to bundle everything into a standalone macOS app. Users don't need Python installed. On first run, config is seeded to `~/.zendo/agent.yaml`.
