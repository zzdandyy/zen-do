.PHONY: install install-agent run-server run-agent test test-ai test-server test-agent test-collectors test-e2e clean setup-hooks fmt build build-agent build-apk restart start stop status logs

PYTHON = python3.11
VENV = .venv
VENV_BIN = $(VENV)/bin

SRC_DIR = server
AGENT_DIR = desktop-agent

# ─── install ────────────────────────────────────────────────

install: $(VENV)/bin/activate
	$(VENV_BIN)/pip install --upgrade pip -q
	$(VENV_BIN)/pip install -r $(SRC_DIR)/requirements.txt -q
	@test -f $(SRC_DIR)/config.yaml || cp $(SRC_DIR)/config.example.yaml $(SRC_DIR)/config.yaml
	@echo "Server deps installed."

install-agent: $(VENV)/bin/activate
	$(VENV_BIN)/pip install --upgrade pip -q
	$(VENV_BIN)/pip install -r $(AGENT_DIR)/requirements.txt -q
	@echo "Desktop agent deps installed."

$(VENV)/bin/activate:
	$(PYTHON) -m venv $(VENV)

# ─── run ────────────────────────────────────────────────────

run-server:
	cd $(SRC_DIR) && ../$(VENV_BIN)/python main.py

run-agent:
	cd $(AGENT_DIR) && ../$(VENV_BIN)/python main.py

# ─── build ──────────────────────────────────────────────────

build:
	bash build.sh
	@echo "→ dist/"

build-agent:
	cd $(AGENT_DIR) && ../$(VENV_BIN)/pip install pyinstaller -q
	rm -rf $(AGENT_DIR)/dist
	cd $(AGENT_DIR) && ../$(VENV_BIN)/pyinstaller \
		--windowed \
		--name "Zendo Agent" \
		--icon Zendo.icns \
		--osx-bundle-identifier com.zendo.agent \
		--add-data "web:web" \
		--add-data "agent.yaml:." \
		--add-data "Zendo.icns:." \
		--hidden-import AppKit \
		--hidden-import Quartz \
		--hidden-import pystray._darwin \
		--hidden-import PIL.Image \
		--hidden-import PIL.ImageDraw \
		--clean \
		main.py
	@echo ""
	@echo "Built: $(AGENT_DIR)/dist/Zendo Agent.app"

build-apk:
	cd android && chmod +x gradlew 2>/dev/null; ./gradlew assembleDebug
	@find android/app/build/outputs -name "*.apk" 2>/dev/null | head -1

# ─── test ───────────────────────────────────────────────────

test: test-ai test-server test-agent test-collectors test-e2e

test-ai:
	@echo "=== AI Tests ==="
	$(VENV_BIN)/python test_ai.py

test-server:
	@echo "=== Server Tests ==="
	$(VENV_BIN)/python test_phase1.py

test-agent:
	@echo "=== Agent Tests ==="
	$(VENV_BIN)/python test_agent.py

test-collectors:
	@echo "=== Collector Tests ==="
	$(VENV_BIN)/python test_collectors.py

test-e2e:
	@echo "=== E2E Test ==="
	$(VENV_BIN)/python test_e2e.py

# ─── setup ──────────────────────────────────────────────────

setup-hooks:
	cd $(AGENT_DIR) && ../$(VENV_BIN)/python -c "from installer import install_git_hooks, install_shell_hook, scan_git_repos; from config import Config; c = Config.load(); repos = scan_git_repos(c.git_scan_paths); print(f'Found {len(repos)} git repos'); print(install_git_hooks(c)); print(install_shell_hook(c))"

# ─── PM2 ────────────────────────────────────────────────────

restart:
	pm2 restart zen-do

start:
	pm2 start server/ecosystem.config.json

stop:
	pm2 stop zen-do

status:
	pm2 status

logs:
	pm2 logs zen-do

# ─── util ───────────────────────────────────────────────────

fmt:
	$(VENV_BIN)/ruff check $(SRC_DIR) $(AGENT_DIR) --fix 2>/dev/null || true
	$(VENV_BIN)/ruff format $(SRC_DIR) $(AGENT_DIR) 2>/dev/null || true

clean:
	rm -rf __pycache__ */__pycache__ */*.pyc
	rm -rf .venv data
