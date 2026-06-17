.PHONY: install run-server run-agent test test-ai test-server test-agent test-collectors test-e2e clean setup-hooks fmt build release deploy deploy-pm2 start stop restart status logs

PYTHON = python3.11
VENV = .venv
VENV_BIN = $(VENV)/bin

SRC_DIR = server
AGENT_DIR = desktop-agent

# ─── install ────────────────────────────────────────────────

install: $(VENV)/bin/activate
	$(VENV_BIN)/pip install --upgrade pip -q
	$(VENV_BIN)/pip install -r $(SRC_DIR)/requirements.txt -q
	$(VENV_BIN)/pip install -r $(AGENT_DIR)/requirements.txt -q
	@test -f $(SRC_DIR)/config.yaml || cp $(SRC_DIR)/config.example.yaml $(SRC_DIR)/config.yaml
	@echo "Installed."

$(VENV)/bin/activate:
	$(PYTHON) -m venv $(VENV)

# ─── run ────────────────────────────────────────────────────

run-server:
	cd $(SRC_DIR) && ../$(VENV_BIN)/python main.py

run-agent:
	cd $(AGENT_DIR) && ../$(VENV_BIN)/python main.py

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
	@echo "(Start server first: make run-server)"
	$(VENV_BIN)/python test_e2e.py

# ─── setup ──────────────────────────────────────────────────

setup-hooks:
	cd $(AGENT_DIR) && ../$(VENV_BIN)/python -c "from installer import install_git_hooks, install_shell_hook, scan_git_repos; from config import Config; c = Config.load(); repos = scan_git_repos(c.git_scan_paths); print(f'Found {len(repos)} git repos'); print(install_git_hooks(c)); print(install_shell_hook(c))"

# ─── util ───────────────────────────────────────────────────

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
	@echo "To distribute: zip the .app and share it."
	@echo "First-time users: right-click → Open (Gatekeeper bypass)."

build:
	bash build.sh
	@echo "→ dist/"

release: build deploy
	@echo "→ Released"

deploy:
	bash deploy/deploy.sh

# ─── PM2 (production) ──────────────────────────────────────────

deploy-pm2: install
	@echo "=== Deploy via PM2 ==="
	pm2 start server/ecosystem.config.json
	pm2 save
	@echo "PM2 started. Run 'make status' to check."

start:
	pm2 start server/ecosystem.config.json

stop:
	pm2 stop zen-do

restart:
	pm2 restart zen-do

status:
	pm2 status

logs:
	pm2 logs zen-do

fmt:
	$(VENV_BIN)/ruff check $(SRC_DIR) $(AGENT_DIR) --fix 2>/dev/null || true
	$(VENV_BIN)/ruff format $(SRC_DIR) $(AGENT_DIR) 2>/dev/null || true

clean:
	rm -rf __pycache__ */__pycache__ */*.pyc
	rm -rf .venv data
