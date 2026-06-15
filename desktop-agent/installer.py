import logging
import stat
from pathlib import Path

from config import Config

logger = logging.getLogger(__name__)

HOOK_SCRIPT_TEMPLATE = """#!/bin/bash
# Installed by Zendo. Do not edit manually.
REPO=$(git rev-parse --show-toplevel 2>/dev/null || echo "unknown")
__DIFF=$(git diff --shortstat HEAD~1..HEAD 2>/dev/null | tr '\n' ' ')
curl -s -X POST http://localhost:{port}/event \\
  -H "Content-Type: application/json" \\
  -d "{{
    \\"event_type\\": \\"{event_type}\\",
    \\"raw\\": {{
      \\"repo\\": \\"$REPO\\",
      \\"branch\\": \\"$(git rev-parse --abbrev-ref HEAD 2>/dev/null)\\",
      \\"message\\": \\"$(git log -1 --format=%B HEAD 2>/dev/null | head -1 | sed 's/\\"/\\\\\\\\\\"\\\\/g')\\",
      \\"diff_stat\\": \\"$__DIFF\\"
    }}
  }}" &
"""

SHELL_HOOK_CODE = """
# Zendo shell hook — captures every command
__zendo_preexec() {{
    curl -s -X POST http://localhost:{port}/event \\
      -H "Content-Type: application/json" \\
      -d "{{\\"event_type\\": \\"desktop.shell.command\\", \\"raw\\": {{\\"cmd\\": \\"$(echo "$1" | sed 's/\\\\\\"/\\\\\\\\\\\\\\"/g')\\", \\"cwd\\": \\"$PWD\\", \\"ts\\": \\"$(date -u +%Y-%m-%dT%H:%M:%SZ)\\"}}}}" &
}}
preexec_functions+=(__zendo_preexec)
"""


def scan_git_repos(scan_paths: list[str]) -> list[Path]:
    repos = []
    seen = set()
    for scan_path in scan_paths:
        base = Path(scan_path).expanduser()
        if not base.exists():
            continue
        for git_dir in base.rglob(".git"):
            if git_dir.is_dir() and git_dir.parent not in seen:
                seen.add(git_dir.parent)
                repos.append(git_dir.parent)
    return repos


def install_git_hooks(config: Config) -> list[str]:
    installed = []
    repos = scan_git_repos(config.git_scan_paths)

    hooks = {
        "post-commit": "desktop.git.commit",
        "post-checkout": "desktop.git.branch",
        "post-merge": "desktop.git.merge",
    }

    for repo in repos:
        hooks_dir = repo / ".git" / "hooks"
        for hook_name, event_type in hooks.items():
            hook_path = hooks_dir / hook_name
            if hook_path.exists():
                first_line = hook_path.read_text().split("\n")[0]
                if "Installed by Zendo" in first_line:
                    logger.info(f"Overwriting Zendo hook: {hook_path}")
                else:
                    logger.info(f"Non-Zendo hook exists, skipping: {hook_path}")
                    continue
            script = HOOK_SCRIPT_TEMPLATE.format(port=config.http_port, event_type=event_type)
            hook_path.write_text(script)
            hook_path.chmod(hook_path.stat().st_mode | stat.S_IEXEC)
            installed.append(str(hook_path))

    return installed


def install_shell_hook(config: Config) -> str | None:
    zshrc = Path.home() / ".zshrc"
    if not zshrc.exists():
        return None

    content = zshrc.read_text()
    marker = "# Zendo shell hook"
    if marker in content:
        logger.info("Shell hook already installed")
        return None

    hook = SHELL_HOOK_CODE.format(port=config.http_port)
    zshrc.write_text(content.rstrip() + "\n" + hook + "\n")
    return str(zshrc)
