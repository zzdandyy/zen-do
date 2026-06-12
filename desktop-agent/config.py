from pathlib import Path

import yaml
from pydantic import BaseModel


class Config(BaseModel):
    server_url: str = "ws://localhost:8765"
    user_id: str = "default"
    pairing_secret: str = "zendo-dev-secret-change-me"
    http_port: int = 19199
    db_path: str = str(Path.home() / ".zendo" / "agent.db")
    watch_paths: list[str] = [str(Path.home())]
    git_scan_paths: list[str] = [str(Path.home() / "projects"), str(Path.home() / "code")]

    @classmethod
    def load(cls, path: str | None = None) -> "Config":
        paths = [Path(p) for p in [path, "agent.yaml", str(Path.home() / ".zendo" / "agent.yaml")] if p]
        for p in paths:
            if p and p.exists():
                data = yaml.safe_load(p.read_text()) or {}
                return cls(**data)
        return cls()
