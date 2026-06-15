#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

DIST="./dist"
rm -rf "$DIST"
mkdir -p "$DIST"

echo "============================================"
echo "  Zendo Build"
echo "============================================"

# ── 1. Android APK ───────────────────────────────────────
echo ""
echo "[1/3] Android APK"

if command -v java &>/dev/null && [ -f android/gradlew ]; then
    (cd android && chmod +x gradlew && ./gradlew assembleDebug)
    APK=$(find android/app/build/outputs -name "*.apk" 2>/dev/null | head -1)
    if [ -n "$APK" ]; then
        mkdir -p "$DIST/android"
        cp "$APK" "$DIST/android/zendo-debug.apk"
        echo "  → dist/android/zendo-debug.apk"
    else
        echo "  WARN: APK not found after build"
    fi
else
    echo "  SKIP: Java SDK not available (build on a dev machine with Android Studio)"
fi

# ── 2. Desktop Agent ─────────────────────────────────────
echo ""
echo "[2/3] Desktop Agent"

AGENT_DIST="$DIST/desktop-agent"
rm -rf "$AGENT_DIST"
mkdir -p "$AGENT_DIST"

cp desktop-agent/*.py "$AGENT_DIST/"
cp desktop-agent/agent.yaml "$AGENT_DIST/"
cp desktop-agent/requirements.txt "$AGENT_DIST/"
cp -r desktop-agent/web "$AGENT_DIST/web/"
[ -f desktop-agent/Zendo.icns ] && cp desktop-agent/Zendo.icns "$AGENT_DIST/"

# Run script
cat > "$AGENT_DIST/run.sh" << 'RUNEOF'
#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
echo "=== Zendo Desktop Agent ==="
if [ ! -d .venv ]; then
    python3 -m venv .venv
    .venv/bin/pip install -r requirements.txt -q
    echo "Dependencies installed."
fi
.venv/bin/python main.py
RUNEOF
chmod +x "$AGENT_DIST/run.sh"

# Package
tar -czf "$DIST/zendo-agent.tar.gz" -C "$DIST" desktop-agent
rm -rf "$AGENT_DIST"
echo "  → dist/zendo-agent.tar.gz"

# ── 3. Server ────────────────────────────────────────────
echo ""
echo "[3/3] Server"

if command -v docker &>/dev/null; then
    docker build -t zen-do-server . 2>&1 | tail -1
    echo "  → Docker image: zen-do-server"
    echo "  → Deploy with: bash deploy/deploy.sh"
else
    echo "  SKIP: Docker not available"
fi

# ── Done ─────────────────────────────────────────────────
echo ""
echo "============================================"
echo "  Output: $DIST/"
echo "============================================"
ls -lh "$DIST/" 2>/dev/null
echo ""
echo "Distributables:"
echo "  Android APK:    dist/android/zendo-debug.apk"
echo "  Desktop Agent:  dist/zendo-agent.tar.gz"
echo "  Server image:   zen-do-server (local Docker)"
