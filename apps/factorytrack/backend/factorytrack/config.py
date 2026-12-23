from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FACTORYTRACK_", env_file=".env", extra="ignore")

    database_url: str
    # Who is signed in: FactoryTrack asks TextileFlow, which owns users and sessions, and never reads its database.
    identity_url: str = "http://127.0.0.1:8010/api/v1/session"
    identity_cache_seconds: float = 30
    # Each virtual device proves who it is with HMAC(device_secret, device code); see devices.py.
    device_secret: str
    layout: str = "knit-floor"
    # A device seen within this many seconds is online; a scan dated further ahead than this is refused.
    device_online_seconds: int = 120
    clock_skew_seconds: int = 300
    # Signs and checks events between GarmentOS services; shared by all of them.
    event_secret: str = Field(default="", validation_alias="GARMENTOS_EVENT_SECRET")


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
