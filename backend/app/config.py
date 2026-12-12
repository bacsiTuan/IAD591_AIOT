from functools import lru_cache
from pathlib import Path
from urllib.parse import quote_plus

from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field

BACKEND_DIR = Path(__file__).resolve().parent.parent

# ---- Business rules (hardcoded on purpose) ----
SLOT_COUNT = 4
PARK_THRESHOLD_MINUTES = 5  # stays longer than this are "parked" and billed
HOURLY_RATE = 1.00  # dollars per full hour
HALF_RATE = 0.50  # remainder under 30 minutes
MAX_IMAGE_BYTES = 10 * 1024 * 1024


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    db_host: str = "localhost"
    db_port: int = 3306
    db_user: str = "root"
    db_password: str = ""
    db_name: str = "smart_parking"
    # Optional full override, e.g. sqlite:///./dev.db (used by tests)
    database_url: str | None = None

    openai_api_key: str = ""
    openai_model: str = "gpt-4o"
    # K is the number of consecutive missing plate readings tolerated; close on K+1.
    # Zero preserves the original immediate-exit baseline used by regression tests.
    tracker_grace_misses: int = Field(default=2, ge=0, le=10)

    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    cors_origins: str = "http://localhost:5173"

    # A separate shared device/control token; never use DB or OpenAI credentials on a camera.
    # Empty disables the camera endpoints until the deployment is configured.
    camera_ws_token: str = ""
    camera_image_timeout_seconds: float = Field(default=30.0, ge=1, le=300)
    camera_idle_timeout_seconds: float = Field(default=60.0, ge=5, le=600)

    @property
    def sqlalchemy_url(self) -> str:
        if self.database_url:
            return self.database_url
        return (
            f"mysql+pymysql://{quote_plus(self.db_user)}:{quote_plus(self.db_password)}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}?charset=utf8mb4"
        )

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
