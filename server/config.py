import os
from pathlib import Path

import yaml
from pydantic import BaseModel


class Config(BaseModel):
    host: str = "0.0.0.0"
    port: int = 8765
    db_path: str = "data/zendo.db"
    pairing_secret: str = "zendo-dev-secret-change-me"
    user_id: str = "default"

    @classmethod
    def load(cls, path: str | None = None) -> "Config":
        if path is None:
            path = os.getenv("ZENDO_CONFIG", "config.yaml")
        data: dict = {}
        if Path(path).exists():
            data = yaml.safe_load(Path(path).read_text()) or {}
        # Env vars take precedence over config file
        _env_map = {"host": str, "port": int, "db_path": str, "pairing_secret": str, "user_id": str}
        for key, typ in _env_map.items():
            env_val = os.getenv(f"ZENDO_{key.upper()}")
            if env_val is not None:
                data[key] = typ(env_val)
        return cls(**data)
