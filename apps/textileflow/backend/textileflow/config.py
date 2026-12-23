from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TEXTILEFLOW_", env_file=".env", extra="ignore")

    database_url: str
    # OFFLINE_DEMO calls no language model: features that need one say so instead of answering.
    # FULL_AI calls the OpenAI-compatible endpoint below. FACTORY_PILOT is still a label only.
    mode: Literal["OFFLINE_DEMO", "FULL_AI", "FACTORY_PILOT"] = "OFFLINE_DEMO"
    # Any OpenAI-compatible chat endpoint. The default is the local model server (`make llm`), so nothing
    # leaves the machine. Pointing this at a hosted provider sends document text to it.
    llm_url: str = "http://127.0.0.1:8090/v1"
    llm_model: str = "default_model"
    llm_api_key: SecretStr | None = None
    llm_timeout_seconds: float = 60
    # Local ONNX embedding model for document search (`make models`). Search works in every mode.
    embed_model_dir: Path = Path(".tools/models/embed")
    jwt_secret: SecretStr = Field(min_length=32)
    session_minutes: int = 480
    cookie_secure: bool = False  # set true behind HTTPS
    upload_dir: Path = Path(".data/uploads")
    max_upload_mb: int = 10
    max_pdf_pages: int = 50
    login_attempts_per_minute: int = 10
    # Signs and checks events between GarmentOS services; shared by all of them.
    event_secret: str = Field(default="", validation_alias="GARMENTOS_EVENT_SECRET")


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
