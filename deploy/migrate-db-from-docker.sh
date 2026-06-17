#!/usr/bin/env bash
set -euo pipefail

# ============================================================
# Migrate DB from Docker volume to host filesystem
# ------------------------------------------------------------
# Copies /data/zendo.db out of the zen-do-data Docker volume
# to /var/lib/zen-do/zendo.db and creates proper directory
# permissions. Run BEFORE switching to PM2 deployment.
# ============================================================

DOCKER_VOLUME="zen-do-data"
CONTAINER="zen-do-server"
HOST_DB_DIR="/var/lib/zen-do"
HOST_DB="$HOST_DB_DIR/zendo.db"

echo "=== DB Migration: Docker volume → host ==="

# ── 1. Ensure DB is in clean state ───────────────────────────
echo "[1/4] Checkpointing WAL..."
if docker ps --format '{{.Names}}' | grep -q "^${CONTAINER}$"; then
    docker stop "$CONTAINER"
    WAS_RUNNING=true
else
    WAS_RUNNING=false
fi

# ── 2. Copy DB from volume ──────────────────────────────────
echo "[2/4] Copying DB from volume..."
mkdir -p "$HOST_DB_DIR"

docker run --rm \
    -v "${DOCKER_VOLUME}:/data" \
    -v "${HOST_DB_DIR}:/host" \
    python:3.12-slim \
    sh -c '
        if [ -f /data/zendo.db ]; then
            cp /data/zendo.db /host/zendo.db
            echo "  Copied zendo.db ($(du -h /host/zendo.db | cut -f1))"
            # Clean up WAL/SHM from copied file
            rm -f /host/zendo.db-wal /host/zendo.db-shm
            # Checkpoint in the copy to ensure clean state
            python -c "
import sqlite3
conn = sqlite3.connect(\"/host/zendo.db\")
conn.execute(\"PRAGMA wal_checkpoint(TRUNCATE)\")
conn.close()
"
            echo "  WAL checkpointed"
        else
            echo "  WARN: /data/zendo.db not found in volume"
        fi
    '

echo "[3/4] Setting permissions..."
chown -R root:root "$HOST_DB_DIR"
chmod 755 "$HOST_DB_DIR"
chmod 644 "$HOST_DB" 2>/dev/null || true

# ── 3. Recreate log directory ───────────────────────────────
mkdir -p /var/log/zen-do
chmod 755 /var/log/zen-do

# ── 4. Restart container if it was running ──────────────────
if [ "$WAS_RUNNING" = true ]; then
    echo "[4/4] Restarting Docker container (still using Docker for now)..."
    docker start "$CONTAINER"
else
    echo "[4/4] Container was already stopped. DB ready for PM2."
fi

echo "=== Done ==="
echo ""
echo "DB location: $HOST_DB"
echo ""
echo "Next steps:"
echo "  1. pm2 start server/ecosystem.config.json"
echo "  2. pm2 save"
echo "  3. sudo nginx -s reload  (after updating nginx configs in deploy/nginx/)"
echo "  4. docker stop zen-do-server && docker rm zen-do-server  (once PM2 is confirmed working)"
