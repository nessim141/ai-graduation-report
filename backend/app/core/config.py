from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[3] / ".env",
        populate_by_name=True,
        extra="ignore",
    )

    app_name: str = "graduation-presentation-generator"
    app_env: Literal["development", "production"] = "development"
    app_host: str = "127.0.0.1"
    app_port: int = 8000
    rate_limit_requests: int = Field(default=120, gt=0)
    rate_limit_window_seconds: int = Field(default=60, gt=0)
    debug: bool = Field(
        default=True,
        validation_alias=AliasChoices("APP_DEBUG", "DEBUG"),
    )
    ai_analysis_provider: Literal["foundry_langgraph", "rule_based"] = "foundry_langgraph"
    database_backend: Literal["sqlite", "postgres"] = "sqlite"
    search_backend: Literal["local", "azure_ai_search"] = "local"
    storage_backend: Literal["local", "azure_blob"] = "local"
    storage_dir: str = "storage"
    database_url: str = "sqlite:///./storage/graduation.db"
    azure_managed_identity_client_id: str | None = None
    azure_key_vault_url: str = "https://kvault-graduation-ai.vault.azure.net/"
    azure_postgres_password_secret_name: str = "postgres-password"
    azure_foundry_api_key_secret_name: str = "foundry-api-key"
    azure_foundry_endpoint: str | None = None
    azure_foundry_api_key: str | None = None
    azure_foundry_chat_deployment: str = "openai--gpt-oss-120b"
    azure_foundry_document_analysis_deployment: str = "gpt-4.1-mini"
    azure_foundry_research_deployment: str = "openai--gpt-oss-120b"
    azure_foundry_architect_deployment: str = "openai--gpt-oss-120b"
    azure_foundry_slide_content_deployment: str = "openai--gpt-oss-120b"
    azure_foundry_quality_deployment: str = "openai--gpt-oss-120b"
    azure_foundry_embedding_deployment: str = "text-embedding-3-large"
    azure_foundry_embedding_dimensions: int = 3072
    azure_foundry_analysis_max_chars: int = 80000
    azure_foundry_timeout_seconds: float = 30.0
    azure_foundry_max_retries: int = 2
    azure_search_endpoint: str | None = None
    azure_search_auth_mode: Literal["azure_cli", "managed_identity", "entra"] = "azure_cli"
    azure_search_index_name: str = Field(
        default="graduation-report-index",
        validation_alias=AliasChoices("AZURE_SEARCH_INDEX", "AZURE_SEARCH_INDEX_NAME"),
    )
    azure_search_top_k: int = 5
    azure_search_connection_timeout_seconds: float = 120.0
    azure_search_read_timeout_seconds: float = 120.0
    azure_storage_account: str | None = None
    azure_storage_account_url: str | None = Field(
        default=None,
        validation_alias=AliasChoices("AZURE_STORAGE_ENDPOINT", "AZURE_STORAGE_ACCOUNT_URL"),
    )
    azure_storage_auth_mode: Literal["sas", "managed_identity"] = "sas"
    azure_storage_reports_sas: str | None = None
    azure_storage_assets_sas: str | None = None
    azure_storage_presentations_sas: str | None = None
    azure_storage_container_reports: str = "reports"
    azure_storage_container_assets: str = "extracted-assets"
    azure_storage_container_outputs: str = "presentations"
    azure_postgres_host: str | None = Field(
        default=None,
        validation_alias=AliasChoices("POSTGRES_HOST", "AZURE_POSTGRES_HOST"),
    )
    azure_postgres_port: int = Field(
        default=5432,
        validation_alias=AliasChoices("POSTGRES_PORT", "AZURE_POSTGRES_PORT"),
    )
    azure_postgres_database: str = Field(
        default="graduation-ai-pg-DB",
        validation_alias=AliasChoices("POSTGRES_DATABASE", "AZURE_POSTGRES_DATABASE"),
    )
    azure_postgres_user: str | None = Field(
        default=None,
        validation_alias=AliasChoices("POSTGRES_USER", "AZURE_POSTGRES_USER"),
    )
    azure_postgres_password: str | None = Field(
        default=None,
        validation_alias=AliasChoices("POSTGRES_PASSWORD", "AZURE_POSTGRES_PASSWORD"),
    )
    azure_postgres_migration_user: str | None = Field(
        default=None,
        validation_alias=AliasChoices("POSTGRES_MIGRATION_USER", "AZURE_POSTGRES_MIGRATION_USER"),
    )
    azure_postgres_migration_password: str | None = Field(
        default=None,
        validation_alias=AliasChoices("POSTGRES_MIGRATION_PASSWORD", "AZURE_POSTGRES_MIGRATION_PASSWORD"),
    )
    azure_postgres_sslmode: Literal["require"] = Field(
        default="require",
        validation_alias=AliasChoices("POSTGRES_SSLMODE", "AZURE_POSTGRES_SSLMODE"),
    )
    azure_postgres_pool_min_size: int = Field(
        default=1,
        validation_alias=AliasChoices("POSTGRES_POOL_MIN_SIZE", "AZURE_POSTGRES_POOL_MIN_SIZE"),
    )
    azure_postgres_pool_max_size: int = Field(
        default=5,
        validation_alias=AliasChoices("POSTGRES_POOL_MAX_SIZE", "AZURE_POSTGRES_POOL_MAX_SIZE"),
    )
    azure_health_check_timeout_seconds: float = 6.0
    azure_storage_timeout_seconds: float = 120.0
    upload_max_bytes: int = 26214400
    azure_health_admin_subjects: str = ""
    applicationinsights_connection_string: str | None = None
    auth_required: bool = False
    azure_tenant_id: str | None = None
    azure_api_client_id: str | None = None
    google_client_id: str | None = None
    cors_origins: str = ""

    @property
    def resolved_database_path(self) -> str:
        if self.database_backend != "sqlite":
            raise ValueError("DATABASE_BACKEND must be sqlite to resolve a local database path")
        prefix = "sqlite:///"
        if not self.database_url.startswith(prefix):
            raise ValueError("This application milestone supports SQLite DATABASE_URL values only")
        return self.database_url[len(prefix):]

    def validate_auth_configuration(self) -> None:
        self.validate_environment_configuration()
        if self.ai_analysis_provider == "foundry_langgraph":
            self.validate_foundry_auth_configuration()
        if self.search_backend == "azure_ai_search":
            self.validate_search_auth_configuration()
        if self.storage_backend == "azure_blob":
            for container in (
                self.azure_storage_container_reports,
                self.azure_storage_container_assets,
                self.azure_storage_container_outputs,
            ):
                self.validate_blob_auth_configuration(container)
        if self.database_backend == "postgres":
            self.validate_postgres_auth_configuration()

    def validate_environment_configuration(self) -> None:
        if self.app_env == "production":
            if (
                not self.azure_managed_identity_client_id
                or not self.azure_managed_identity_client_id.strip()
            ):
                raise ValueError(
                    "AZURE_MANAGED_IDENTITY_CLIENT_ID is required in production."
                )
            key_vault_url = urlsplit(self.azure_key_vault_url)
            if key_vault_url.scheme != "https" or not key_vault_url.netloc:
                raise ValueError(
                    "AZURE_KEY_VAULT_URL must be an HTTPS URL in production."
                )
            developer_credentials = (
                self.azure_foundry_api_key,
                self.azure_postgres_password,
                self.azure_storage_reports_sas,
                self.azure_storage_assets_sas,
                self.azure_storage_presentations_sas,
                self.azure_postgres_migration_user,
                self.azure_postgres_migration_password,
            )
            if any(developer_credentials):
                raise ValueError(
                    "Development credentials must not be configured in production."
                )

    def validate_foundry_auth_configuration(self) -> None:
        if not self.azure_foundry_endpoint:
            raise ValueError("AZURE_FOUNDRY_ENDPOINT is required for Microsoft Foundry.")
        if self.app_env == "development" and not self.azure_foundry_api_key:
            raise ValueError("AZURE_FOUNDRY_API_KEY is required in development.")
        if self.app_env == "production" and not self.azure_foundry_api_key_secret_name.strip():
            raise ValueError("AZURE_FOUNDRY_API_KEY_SECRET_NAME must not be empty.")
        if self.azure_foundry_embedding_dimensions < 1:
            raise ValueError("AZURE_FOUNDRY_EMBEDDING_DIMENSIONS must be positive.")
        deployments = (
            self.azure_foundry_chat_deployment,
            self.azure_foundry_document_analysis_deployment,
            self.azure_foundry_research_deployment,
            self.azure_foundry_architect_deployment,
            self.azure_foundry_slide_content_deployment,
            self.azure_foundry_quality_deployment,
            self.azure_foundry_embedding_deployment,
        )
        if any(not deployment.strip() for deployment in deployments):
            raise ValueError("All configured Foundry deployment names must be non-empty.")

    def validate_blob_auth_configuration(self, container: str) -> None:
        if not self.azure_storage_account_url and not self.azure_storage_account:
            raise ValueError("AZURE_STORAGE_ENDPOINT or AZURE_STORAGE_ACCOUNT is required.")
        expected_mode = "sas" if self.app_env == "development" else "managed_identity"
        if self.azure_storage_auth_mode != expected_mode:
            raise ValueError(
                f"AZURE_STORAGE_AUTH_MODE must be {expected_mode} in {self.app_env}."
            )
        if self.app_env == "production":
            return
        sas_by_container = {
            self.azure_storage_container_reports: self.azure_storage_reports_sas,
            self.azure_storage_container_assets: self.azure_storage_assets_sas,
            self.azure_storage_container_outputs: self.azure_storage_presentations_sas,
        }
        if not sas_by_container.get(container):
            raise ValueError("A SAS token is required for the selected Azure Blob container.")

    def validate_search_auth_configuration(self) -> None:
        if not self.azure_search_endpoint:
            raise ValueError("AZURE_SEARCH_ENDPOINT is required for Azure AI Search.")
        expected_mode = "azure_cli" if self.app_env == "development" else "managed_identity"
        legacy_development_entra_mode = (
            self.app_env == "development" and self.azure_search_auth_mode == "entra"
        )
        if self.azure_search_auth_mode != expected_mode and not legacy_development_entra_mode:
            raise ValueError(
                f"AZURE_SEARCH_AUTH_MODE must be {expected_mode} in {self.app_env}."
            )

    def validate_postgres_auth_configuration(self) -> None:
        if not self.azure_postgres_host or not self.azure_postgres_user:
            raise ValueError("POSTGRES_HOST and POSTGRES_USER are required for PostgreSQL.")
        if self.app_env == "development" and not self.azure_postgres_password:
            raise ValueError("POSTGRES_PASSWORD is required in development.")
        if self.app_env == "production" and not self.azure_postgres_password_secret_name.strip():
            raise ValueError("POSTGRES_PASSWORD_SECRET_NAME must not be empty.")
        if self.azure_postgres_pool_min_size < 1:
            raise ValueError("POSTGRES_POOL_MIN_SIZE must be at least 1.")
        if self.azure_postgres_pool_max_size < self.azure_postgres_pool_min_size:
            raise ValueError("POSTGRES_POOL_MAX_SIZE must be greater than or equal to POSTGRES_POOL_MIN_SIZE.")

    def validate_postgres_migration_configuration(self) -> None:
        if self.app_env == "production":
            raise ValueError(
                "PostgreSQL migrations must be run from a development environment."
            )
        if not self.azure_postgres_host:
            raise ValueError("POSTGRES_HOST is required for PostgreSQL migrations.")
        if not self.azure_postgres_migration_user or not self.azure_postgres_migration_password:
            raise ValueError(
                "POSTGRES_MIGRATION_USER and POSTGRES_MIGRATION_PASSWORD are required for migrations."
            )


settings = Settings()
