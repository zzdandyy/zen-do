#!/usr/bin/env bash
set -euo pipefail

# ============================================================
# zen-do server deploy script
# ------------------------------------------------------------
# Deploys the zen-do FastAPI server behind the existing nginx.
# Run from the repo root:  bash deploy/deploy.sh
# ============================================================

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
IMAGE="zen-do-server"
CONTAINER="zen-do-server"
PORT="${ZENDO_PORT:-8765}"
NGINX_LOCATIONS="/root/docker-apps/nginx/conf.d/locations"
NGINX_CONTAINER="nginx-web"

echo "=== zen-do deploy ==="

# ── 1. Build Docker image ──────────────────────────────────
echo "[1/5] Building Docker image..."
cd "$REPO_ROOT"
docker build -t "$IMAGE" .

# ── 2. Stop and remove existing container ──────────────────
if docker ps -a --format '{{.Names}}' | grep -q "^${CONTAINER}$"; then
    echo "[2/5] Stopping existing container..."
    docker stop "$CONTAINER" 2>/dev/null || true
    docker rm "$CONTAINER" 2>/dev/null || true
else
    echo "[2/5] No existing container to stop."
fi

# ── 3. Start new container ─────────────────────────────────
echo "[3/5] Starting container on port $PORT..."
docker run -d \
    --name "$CONTAINER" \
    --network bridge \
    --restart unless-stopped \
    -p "${PORT}:8765" \
    -e "ZENDO_DB_PATH=/data/zendo.db" \
    -e "ZENDO_PORT=8765" \
    ${ANTHROPIC_API_KEY:+-e "ANTHROPIC_API_KEY=$ANTHROPIC_API_KEY"} \
    -v zen-do-data:/data \
    "$IMAGE"

# ── 4. Install nginx locations ─────────────────────────────
echo "[4/5] Installing nginx configs..."
cp "$REPO_ROOT/deploy/nginx/zen-do.api.conf" "$NGINX_LOCATIONS/"
cp "$REPO_ROOT/deploy/nginx/zen-do.ws.conf" "$NGINX_LOCATIONS/"

if docker exec "$NGINX_CONTAINER" nginx -t 2>&1; then
    docker exec "$NGINX_CONTAINER" nginx -s reload
    echo "  nginx reloaded OK"
else
    echo "  ERROR: nginx config test failed. Check syntax and try again."
    exit 1
fi

# ── 5. Health check ────────────────────────────────────────
echo "[5/5] Health check..."
sleep 2
if curl -sf https://yuyuyu.uno/zen-do/api/ping > /dev/null 2>&1; then
    echo "  OK: https://yuyuyu.uno/zen-do/api/ping"
else
    echo "  WARN: Health check failed. Check logs: docker logs $CONTAINER"
fi

echo "=== Done ==="
echo ""
echo "Server  : https://yuyuyu.uno/zen-do/api/"
echo "WS      : wss://yuyuyu.uno/ws/{user_id}/{device_type}"
echo "Logs    : docker logs -f $CONTAINER"
