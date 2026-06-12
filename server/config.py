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
    def load(cls, path: str = "config.yaml") -> "Config":
        if Path(path).exists():
            data = yaml.safe_load(Path(path).read_text()) or {}
            return cls(**data)
        return cls()
