"""Settings, read from the environment (and from .env for local work)."""
import json
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    tenants_file: Path = ROOT / "seed" / "tenants.json"
    host: str = "0.0.0.0"
    port: int = 8000
    log_level: str = "INFO"
    pool_size: int = 10
    worker_threads: int = 2
    # How long a replaced clean table is kept, so reads already using it can finish.
    replaced_build_grace_seconds: int = 600
    activation_timeout_seconds: int = 900

    def load_api_keys(self) -> dict[str, str]:
        """API key -> school group."""
        return json.loads(self.tenants_file.read_text(encoding="utf-8"))
