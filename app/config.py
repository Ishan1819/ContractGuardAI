from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, Field, SecretStr


PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


class Settings(BaseModel):
    nvidia_api_key: SecretStr = Field(alias="NVIDIA_API_KEY")
    nvidia_base_url: str = Field(
        default="https://integrate.api.nvidia.com/v1",
        alias="NVIDIA_BASE_URL",
    )
    nvidia_model: str = Field(
        default="nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
        alias="NVIDIA_MODEL",
    )
    temperature: float = Field(default=0.6, alias="NVIDIA_TEMPERATURE")
    top_p: float = Field(default=0.95, alias="NVIDIA_TOP_P")
    max_tokens: int = Field(default=65536, alias="NVIDIA_MAX_TOKENS")
    reasoning_budget: int = Field(
        default=16384,
        alias="NVIDIA_REASONING_BUDGET",
    )
    database_path: str = Field(
        default="storage/data.db",
        alias="CONTRACTGUARD_DB_PATH",
    )

    model_config = {"populate_by_name": True}


@lru_cache
def get_settings() -> Settings:
    import os

    required = ("NVIDIA_API_KEY",)
    missing = [name for name in required if not os.getenv(name)]
    if missing:
        raise RuntimeError(
            "Missing required environment variables: " + ", ".join(missing)
        )
    return Settings.model_validate(os.environ)
