#!/usr/bin/env bash
set -euo pipefail

# ============================================================
# zen-do server deploy script
# ------------------------------------------------------------
# Deploys the zen-do FastAPI server behind nginx.
# Default: PM2 mode. Pass --docker for Docker mode.
# Run from the repo root:  bash deploy/deploy.sh [--docker]
# ============================================================

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MODE="${1:-pm2}"  # "pm2" or "docker"
PORT="${ZENDO_PORT:-8765}"
NGINX_LOCATIONS="/root/docker-apps/nginx/conf.d/locations"
NGINX_CONTAINER="nginx-web"

echo "=== zen-do deploy ($MODE) ==="

# ── Install nginx locations (both modes need this) ──────────
install_nginx() {
    echo "[nginx] Installing configs..."
    cp "$REPO_ROOT/deploy/nginx/zen-do.api.conf" "$NGINX_LOCATIONS/"
    cp "$REPO_ROOT/deploy/nginx/zen-do.ws.conf" "$NGINX_LOCATIONS/"

    if docker exec "$NGINX_CONTAINER" nginx -t 2>&1; then
        docker exec "$NGINX_CONTAINER" nginx -s reload
        echo "  nginx reloaded OK"
    else
        echo "  ERROR: nginx config test failed."
        exit 1
    fi
}

# ── PM2 mode ───────────────────────────────────────────────
if [ "$MODE" = "pm2" ]; then
    echo "[pm2] Installing Python deps..."
    cd "$REPO_ROOT"
    make install

    echo "[pm2] Starting server..."
    pm2 start server/ecosystem.config.json 2>/dev/null || pm2 restart zen-do
    pm2 save

    install_nginx

    echo "[pm2] Health check..."
    sleep 3
    if curl -sf https://yuyuyu.uno/zen-do/api/ping > /dev/null 2>&1; then
        echo "  OK: https://yuyuyu.uno/zen-do/api/ping"
    else
        echo "  WARN: Health check failed. Check: pm2 logs zen-do"
    fi

    echo "=== Done ==="
    echo ""
    echo "Server  : https://yuyuyu.uno/zen-do/api/"
    echo "WS      : wss://yuyuyu.uno/ws/{user_id}/{device_type}"
    echo "Logs    : pm2 logs zen-do"
    echo "Status  : pm2 status"

# ── Docker mode (legacy) ────────────────────────────────────
elif [ "$MODE" = "docker" ]; then
    IMAGE="zen-do-server"
    CONTAINER="zen-do-server"

    echo "[1/5] Building Docker image..."
    cd "$REPO_ROOT"
    docker build -t "$IMAGE" .

    if docker ps -a --format '{{.Names}}' | grep -q "^${CONTAINER}$"; then
        echo "[2/5] Stopping existing container..."
        docker stop "$CONTAINER" 2>/dev/null || true
        docker rm "$CONTAINER" 2>/dev/null || true
    else
        echo "[2/5] No existing container."
    fi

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

    install_nginx

    echo "[5/5] Health check..."
    sleep 2
    if curl -sf https://yuyuyu.uno/zen-do/api/ping > /dev/null 2>&1; then
        echo "  OK: https://yuyuyu.uno/zen-do/api/ping"
    else
        echo "  WARN: Health check failed. Check: docker logs $CONTAINER"
    fi

    echo "=== Done ==="
    echo ""
    echo "Logs    : docker logs -f $CONTAINER"
else
    echo "ERROR: Unknown mode '$MODE'. Use 'pm2' or 'docker'."
    exit 1
fi
