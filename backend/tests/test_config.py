from app.core.config import Settings


def test_settings_accept_requested_environment_names(monkeypatch):
    monkeypatch.setenv("APP_DEBUG", "false")
    monkeypatch.setenv("APP_HOST", "0.0.0.0")
    monkeypatch.setenv("APP_PORT", "8001")
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("AZURE_SEARCH_INDEX", "graduation-report-index")
    monkeypatch.setenv("AZURE_STORAGE_AUTH_MODE", "sas")
    monkeypatch.setenv("AZURE_STORAGE_ACCOUNT", "storage-account")
    monkeypatch.setenv("AZURE_STORAGE_ENDPOINT", "https://storage.example/")
    monkeypatch.setenv("POSTGRES_HOST", "postgres.example")
    monkeypatch.setenv("POSTGRES_PORT", "5433")
    monkeypatch.setenv("POSTGRES_DATABASE", "graduation")
    monkeypatch.setenv("POSTGRES_USER", "app-user")
    monkeypatch.setenv("POSTGRES_PASSWORD", "test-only-password")
    monkeypatch.setenv("POSTGRES_SSLMODE", "require")
    monkeypatch.setenv("POSTGRES_POOL_MIN_SIZE", "2")
    monkeypatch.setenv("POSTGRES_POOL_MAX_SIZE", "7")

    settings = Settings(_env_file=None)

    assert settings.debug is False
    assert settings.app_host == "0.0.0.0"
    assert settings.app_port == 8001
    assert settings.app_env == "development"
    assert settings.azure_search_index_name == "graduation-report-index"
    assert settings.azure_storage_account == "storage-account"
    assert settings.azure_storage_account_url == "https://storage.example/"
    assert settings.azure_postgres_host == "postgres.example"
    assert settings.azure_postgres_port == 5433
    assert settings.azure_postgres_database == "graduation"
    assert settings.azure_postgres_user == "app-user"
    assert settings.azure_postgres_password == "test-only-password"
    assert settings.azure_postgres_pool_min_size == 2
    assert settings.azure_postgres_pool_max_size == 7


def test_model_gateway_deployments_are_environment_configurable(monkeypatch):
    monkeypatch.setenv("AZURE_FOUNDRY_DOCUMENT_ANALYSIS_DEPLOYMENT", "gpt-4.1-mini")
    monkeypatch.setenv("AZURE_FOUNDRY_RESEARCH_DEPLOYMENT", "openai--gpt-oss-120b")
    monkeypatch.setenv("AZURE_FOUNDRY_ARCHITECT_DEPLOYMENT", "architect-deployment")
    monkeypatch.setenv("AZURE_FOUNDRY_SLIDE_CONTENT_DEPLOYMENT", "slide-deployment")
    monkeypatch.setenv("AZURE_FOUNDRY_QUALITY_DEPLOYMENT", "review-deployment")
    monkeypatch.setenv("AZURE_FOUNDRY_EMBEDDING_DEPLOYMENT", "text-embedding-3-large")
    monkeypatch.setenv("AZURE_FOUNDRY_EMBEDDING_DIMENSIONS", "3072")

    settings = Settings(_env_file=None)

    assert settings.azure_foundry_document_analysis_deployment == "gpt-4.1-mini"
    assert settings.azure_foundry_research_deployment == "openai--gpt-oss-120b"
    assert settings.azure_foundry_architect_deployment == "architect-deployment"
    assert settings.azure_foundry_slide_content_deployment == "slide-deployment"
    assert settings.azure_foundry_quality_deployment == "review-deployment"
    assert settings.azure_foundry_embedding_deployment == "text-embedding-3-large"
    assert settings.azure_foundry_embedding_dimensions == 3072


def test_secret_mode_validation_requires_selected_service_credentials():
    settings = Settings(
        _env_file=None,
        ai_analysis_provider="foundry_langgraph",
        database_backend="postgres",
        storage_backend="local",
        azure_foundry_endpoint="https://foundry.example",
    )

    try:
        settings.validate_auth_configuration()
    except ValueError as exc:
        assert str(exc) == "AZURE_FOUNDRY_API_KEY is required in development."
    else:
        raise AssertionError("Missing selected mode credentials must be rejected.")


def test_sas_mode_requires_each_configured_container():
    settings = Settings(
        _env_file=None,
        azure_storage_auth_mode="sas",
        storage_backend="azure_blob",
        azure_storage_account_url="https://storage.example/",
        azure_storage_reports_sas="reports-placeholder",
        azure_storage_assets_sas="assets-placeholder",
        azure_storage_presentations_sas=None,
    )

    try:
        settings.validate_blob_auth_configuration(settings.azure_storage_container_outputs)
    except ValueError as exc:
        assert "SAS token is required" in str(exc)
        assert "placeholder" not in str(exc)
    else:
        raise AssertionError("Each active container must have its own SAS.")


def test_postgres_pool_settings_are_validated():
    settings = Settings(
        _env_file=None,
        azure_postgres_host="postgres.example",
        azure_postgres_user="app",
        azure_postgres_password="test-only-password",
        azure_postgres_pool_min_size=4,
        azure_postgres_pool_max_size=2,
    )

    try:
        settings.validate_postgres_auth_configuration()
    except ValueError as exc:
        assert str(exc) == (
            "POSTGRES_POOL_MAX_SIZE must be greater than or equal to POSTGRES_POOL_MIN_SIZE."
        )
    else:
        raise AssertionError("An invalid pool range must be rejected.")


def test_production_rejects_missing_uami_and_development_credentials():
    settings = Settings(
        _env_file=None,
        app_env="production",
        azure_managed_identity_client_id=None,
    )
    try:
        settings.validate_environment_configuration()
    except ValueError as exc:
        assert "AZURE_MANAGED_IDENTITY_CLIENT_ID" in str(exc)
    else:
        raise AssertionError("Production must require the configured UAMI.")

    settings.azure_managed_identity_client_id = "uami-client-id"
    settings.azure_foundry_api_key = "developer-key"
    try:
        settings.validate_environment_configuration()
    except ValueError as exc:
        assert "Development credentials" in str(exc)
        assert "developer-key" not in str(exc)
    else:
        raise AssertionError("Production must reject development credentials.")


def test_production_requires_managed_identity_auth_modes_for_selected_services():
    settings = Settings(
        _env_file=None,
        app_env="production",
        azure_managed_identity_client_id="uami-client-id",
        storage_backend="azure_blob",
        azure_storage_account_url="https://storage.example/",
        azure_storage_auth_mode="sas",
    )

    try:
        settings.validate_blob_auth_configuration(settings.azure_storage_container_reports)
    except ValueError as exc:
        assert "AZURE_STORAGE_AUTH_MODE must be managed_identity" in str(exc)
    else:
        raise AssertionError("Production must reject SAS authentication.")
