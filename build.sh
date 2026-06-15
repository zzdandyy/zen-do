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

# ── 2. Desktop Agent (.app) ─────────────────────────────
echo ""
echo "[2/3] Desktop Agent"

if [[ "$(uname)" == "Darwin" ]] && command -v python3 &>/dev/null; then
    if [ ! -d .venv ]; then
        make install 2>&1 | tail -1
    fi
    make build-agent 2>&1 | tail -5
    APP="desktop-agent/dist/Zendo Agent.app"
    if [ -d "$APP" ]; then
        mkdir -p "$DIST/macos"
        cp -R "$APP" "$DIST/macos/"
        echo "  → dist/macos/Zendo Agent.app"
    else
        echo "  WARN: .app not found — PyInstaller build may have failed"
    fi
else
    echo "  SKIP: macOS required (build on a Mac with PyInstaller)"
fi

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
echo "  Desktop Agent:  dist/macos/Zendo Agent.app"
echo "  Server image:   zen-do-server (local Docker)"
