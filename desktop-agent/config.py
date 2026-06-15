import sys
from pathlib import Path

import yaml
from pydantic import BaseModel


def _is_frozen() -> bool:
    return getattr(sys, "frozen", False)


def _bundled_dir() -> Path:
    if _is_frozen():
        return Path(sys._MEIPASS)
    return Path(__file__).parent


class Config(BaseModel):
    server_url: str = "ws://localhost:8765"
    user_id: str = "default"
    pairing_secret: str = "zendo-dev-secret-change-me"
    http_port: int = 19199
    db_path: str = str(Path.home() / ".zendo" / "agent.db")
    watch_paths: list[str] = [
        str(Path.home() / "code"),
        str(Path.home() / "projects"),
    ]
    git_scan_paths: list[str] = [
        str(Path.home() / "code"),
        str(Path.home() / "projects"),
    ]

    @classmethod
    def load(cls, path: str | None = None) -> "Config":
        if path is not None:
            p = Path(path)
        elif _is_frozen():
            p = Path.home() / ".zendo" / "agent.yaml"
            if not p.exists():
                _seed_config(p)
        else:
            p = Path("agent.yaml")
        if p.exists():
            data = yaml.safe_load(p.read_text()) or {}
            return cls(**data)
        return cls()


def _seed_config(target: Path) -> None:
    bundled = _bundled_dir() / "agent.yaml"
    if bundled.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(bundled.read_text())
