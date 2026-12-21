from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[3] / ".env",
        extra="ignore",
    )

    storage_dir: str = "storage"
    azure_ai_inference_endpoint: str | None = None
    azure_ai_inference_model: str = "gpt-4o-mini"
    auth_required: bool = False
    azure_tenant_id: str | None = None
    azure_api_client_id: str | None = None
    google_client_id: str | None = None
    cors_origins: str = ""


settings = Settings()
