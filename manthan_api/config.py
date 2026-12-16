from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    db_path: str = "./data/omniscient.sqlite3"
    blob_dir: str = "./data/blobs"
    jwt_secret: str = ""
    profile: str = "demo"  # demo | codespaces | lite | colab-eval
    access_ttl_s: int = 30 * 60
    refresh_ttl_s: int = 7 * 24 * 3600
    cookie_secure: bool = False
    allow_registration: bool = True
    cors_origins: tuple[str, ...] = field(default_factory=lambda: ("http://localhost:5173", "http://127.0.0.1:5173"))
    max_failed_logins: int = 5
    lockout_window_s: int = 15 * 60

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv()
        e = os.environ.get
        return cls(
            db_path=e("OMNI_DB_PATH", cls.db_path),
            blob_dir=e("OMNI_BLOB_DIR", cls.blob_dir),
            jwt_secret=e("OMNI_JWT_SECRET", ""),
            profile=e("OMNI_PROFILE", "demo"),
            cookie_secure=e("OMNI_COOKIE_SECURE", "false").lower() == "true",
            allow_registration=e("OMNI_ALLOW_REGISTRATION", "true").lower() == "true",
        )

    def require_secret(self) -> str:
        if len(self.jwt_secret) < 32:
            raise RuntimeError("OMNI_JWT_SECRET missing or too short. Run `omni setup` to generate one.")
        return self.jwt_secret

    def ensure_dirs(self) -> None:
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        Path(self.blob_dir).mkdir(parents=True, exist_ok=True)
