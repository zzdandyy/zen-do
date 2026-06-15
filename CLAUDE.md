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

**Env vars take precedence over config.yaml keys.** All `ZENDO_*` env vars override corresponding config fields (e.g. `ZENDO_PORT=8765` overrides `port` in yaml). `ANTHROPIC_API_KEY` is passed through to the AI client.

## Key Files

- `docs/PRD.md` — product requirements
- `docs/ARCHITECTURE.md` — full technical architecture
- `docs/UI_DESIGN.md` — design system (dark theme, colors, typography)
- `server/main.py` — FastAPI entry point, WS handler, REST API
- `server/ai/client.py` — DeepSeek LLM client (Anthropic-compatible API)
- `server/ai/voice_parser.py` — transcript → structured data (todos/consumptions/commands/notes)
- `server/ai/summarizer.py` — day events → markdown summary
- `server/hub.py` — WebSocket device pair connection hub
- `server/store.py` — SQLite event store (WAL mode, aiosqlite)
- `desktop-agent/main.py` — Agent orchestrator
- `desktop-agent/http_server.py` — Hook receiver + web UI server (:19199)
- `desktop-agent/ws_client.py` — WebSocket client + offline queue
- `desktop-agent/installer.py` — Git hook + shell hook installation
- `desktop-agent/web/` — Web UI SPA (timeline + summary views)
- `browser-extension/background.js` — Tab visit + idle tracking
- `android/` — Android app (Kotlin + Compose)
- `android/app/src/main/java/com/zendo/app/config/AppConfig.kt` — Android server URL + user ID config
- `android/app/src/main/java/com/zendo/app/MainActivity.kt` — Activity entry point + runtime permission requests
- `android/app/src/main/java/com/zendo/app/ui/screens/SettingsScreen.kt` — Settings UI + permission status shortcuts

## Server Data Flow

```
Device WS → hub.connect() → receive loop:
  EVENT        → store.insert() → ACK → (if voice: spawn ai parse)
  COMMAND      → store.insert() → relay to desktop
  COMMAND_RESULT → store.insert() → relay to mobile
  HEARTBEAT    → ACK
```

## Config

All three endpoints share the same server URL. Change one config file per platform to switch between local dev and production.

| Platform | Config file | Key | Dev default | Production |
|----------|-------------|-----|-------------|------------|
| Server | `server/config.yaml` + env | `ZENDO_PORT` etc. | `8765` | `8765` |
| Desktop | `desktop-agent/agent.yaml` | `server_url` | `ws://localhost:8765` | `wss://yuyuyu.uno` |
| Android | `android/.../config/AppConfig.kt` | `SERVER_URL` | `ws://10.0.2.2:8765` | `wss://yuyuyu.uno` |

Server reads `server/config.yaml` (gitignored). All keys overridable via `ZENDO_*` env vars. AI key set via `ANTHROPIC_API_KEY` env var or `ai.api_key` in config.
