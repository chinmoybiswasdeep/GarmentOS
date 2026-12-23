from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TEXTILEFLOW_", env_file=".env", extra="ignore")

    database_url: str
    jwt_secret: SecretStr = Field(min_length=32)
    session_minutes: int = 480
    cookie_secure: bool = False  # set true behind HTTPS
    upload_dir: Path = Path(".data/uploads")
    max_upload_mb: int = 10
    max_pdf_pages: int = 50
    login_attempts_per_minute: int = 10


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
