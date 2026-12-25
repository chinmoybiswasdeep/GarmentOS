from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="VISIONQC_", env_file=".env", extra="ignore")

    database_url: str
    # FACTORY_PILOT refuses settings that are only safe on a developer's machine (garmentos_integration.hardening).
    mode: Literal["OFFLINE_DEMO", "FULL_AI", "FACTORY_PILOT"] = "OFFLINE_DEMO"
    # Fitted models (`make fit-vision`) and the images and heat maps of inspections.
    model_dir: Path = Path(".data/visionqc/models")
    image_dir: Path = Path(".data/visionqc/images")
    # Who is signed in: VisionQC asks TextileFlow, which owns users and sessions, and never reads its database.
    identity_url: str = "http://127.0.0.1:8010/api/v1/session"
    identity_cache_seconds: float = 30
    max_upload_mb: int = 10
    # A camera or replay client counts as online if it sent a heartbeat or an image this recently.
    device_online_seconds: float = 120


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
