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
│   └── app/src/main/java/com/zendo/app/
│       ├── data/         Room DB, WebSocket client, repository
│       ├── viewmodel/    MainViewModel
│       ├── ui/           Timeline, Summary, Voice overlay, Settings
│       └── navigation/   NavGraph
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

## Configuration

Server reads `server/config.yaml` (gitignored):
```yaml
host: "0.0.0.0"
port: 8765
db_path: "data/zendo.db"
user_id: "default"
ai:
  api_key: "sk-..."
  base_url: "https://api.deepseek.com/anthropic"
```

Desktop agent reads `~/.zendo/agent.yaml` or `desktop-agent/agent.yaml` (optional, defaults work).
