from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

LOCAL_LLM_URL = "http://127.0.0.1:8090/v1"
# The weights `make models` downloads and `make llm` serves (scripts/dev.py MODELS["chat"]; a test keeps
# the two equal). The local server answers to an alias, so the name is recorded from here.
LOCAL_LLM_NAME = "mlx-community/Qwen3-4B-Instruct-2507-4bit@50d42775"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TEXTILEFLOW_", env_file=".env", extra="ignore")

    database_url: str
    # OFFLINE_DEMO calls no language model: features that need one say so instead of answering.
    # FULL_AI calls the OpenAI-compatible endpoint below. FACTORY_PILOT is still a label only.
    mode: Literal["OFFLINE_DEMO", "FULL_AI", "FACTORY_PILOT"] = "OFFLINE_DEMO"
    # Any OpenAI-compatible chat endpoint. The default is the local model server (`make llm`), so nothing
    # leaves the machine. Pointing this at a hosted provider sends document text to it.
    llm_url: str = LOCAL_LLM_URL
    llm_model: str = "default_model"  # what the request asks for; the local server answers to this alias
    # The model's real name, recorded with every AI run. Empty: the pinned local model when llm_url is the
    # local server, else llm_model.
    llm_name: str | None = None
    llm_api_key: SecretStr | None = None
    # A model server that is not on this machine receives document text; only the owner can allow that.
    allow_remote_llm: bool = False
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
