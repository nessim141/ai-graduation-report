from fastapi.testclient import TestClient

from app.core.auth import Principal, require_principal
from app.core.config import Settings, settings
from app.main import app
from app.repositories import postgres_repository
from app.services import azure_health, azure_openai_model_gateway, blob_storage, search_service
from app.services.azure_openai_model_gateway import AzureOpenAIModelGateway


def test_health_checks_are_independent_and_do_not_return_exception_details(monkeypatch):
    executed = []

    def check(name, should_fail=False):
        def run(timeout):
            executed.append((name, timeout))
            if should_fail:
                raise RuntimeError("sensitive provider detail")
        return run

    monkeypatch.setattr(settings, "azure_health_check_timeout_seconds", 0.5)
    monkeypatch.setattr(
        azure_health.blob_storage,
        "check_container_access",
        lambda container, timeout: check("blob")(timeout),
    )
    monkeypatch.setattr(azure_health.search_service, "check_index_access", check("search", True))
    class FakeGateway:
        def check_chat_deployment_access(self, deployment, timeout):
            check("foundry")(timeout)

    monkeypatch.setattr(azure_health, "get_model_gateway", lambda: FakeGateway())
    monkeypatch.setattr(azure_health, "check_postgres_access", check("postgres"))

    result = azure_health.check_azure_services()

    assert {name for name, _ in executed} == {"blob", "search", "foundry", "postgres"}
    assert all(timeout == 0.5 for _, timeout in executed)
    assert result["azure_ai_search"]["status"] == "unhealthy"
    assert result["blob_storage"]["status"] == "healthy"
    assert result["application_insights"]["status"] in {"configured", "unconfigured"}
    assert result["azure_configuration"]["status"] in {"healthy", "unhealthy"}
    assert "sensitive provider detail" not in repr(result)


def test_health_check_marks_slow_service_timed_out_and_runs_other_checks(monkeypatch, caplog):
    import time

    executed = []

    def slow_check(timeout):
        executed.append("slow-started")
        time.sleep(0.25)

    def quick_check(timeout):
        executed.append("quick")

    monkeypatch.setattr(settings, "azure_health_check_timeout_seconds", 0.05)
    monkeypatch.setattr(
        azure_health.blob_storage,
        "check_container_access",
        lambda container, timeout: slow_check(timeout),
    )
    monkeypatch.setattr(azure_health.search_service, "check_index_access", quick_check)
    class FakeGateway:
        def check_chat_deployment_access(self, deployment, timeout):
            quick_check(timeout)

    monkeypatch.setattr(azure_health, "get_model_gateway", lambda: FakeGateway())
    monkeypatch.setattr(azure_health, "check_postgres_access", quick_check)

    result = azure_health.check_azure_services()

    assert result["blob_storage"]["status"] == "timeout"
    assert result["azure_ai_search"]["status"] == "healthy"
    assert result["microsoft_foundry"]["status"] == "healthy"
    assert result["postgresql"]["status"] == "healthy"
    assert "quick" in executed
    assert not any(
        record.integration == "blob_storage" and "passed" in record.message
        for record in caplog.records
    )


def test_azure_health_endpoint_is_accessible_in_development(monkeypatch):
    monkeypatch.setattr(settings, "app_env", "development")
    monkeypatch.setattr(settings, "auth_required", False)
    monkeypatch.setattr(Settings, "validate_auth_configuration", lambda self: None)
    monkeypatch.setattr(
        "app.main.check_azure_services",
        lambda: {
            "blob_storage": {"status": "healthy", "duration_ms": 1},
            "azure_ai_search": {"status": "unhealthy", "duration_ms": 2},
            "microsoft_foundry": {"status": "healthy", "duration_ms": 3},
            "postgresql": {"status": "healthy", "duration_ms": 1},
        },
    )

    with TestClient(app) as client:
        response = client.get("/health/azure")

    assert response.status_code == 503
    assert response.json()["status"] == "unhealthy"
    assert response.json()["services"]["azure_ai_search"]["status"] == "unhealthy"
    assert "credential" not in response.text.lower()


def test_azure_health_endpoint_requires_configured_admin_outside_development(monkeypatch):
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "auth_required", True)
    monkeypatch.setattr(settings, "azure_health_admin_subjects", "azure-admin")
    monkeypatch.setattr(Settings, "validate_auth_configuration", lambda self: None)
    monkeypatch.setattr(
        "app.main.get_azure_credential",
        lambda: type("Credential", (), {"get_token": lambda self, scope: object()})(),
    )
    monkeypatch.setattr("app.main.check_azure_services", lambda: {})
    app.dependency_overrides[require_principal] = lambda: Principal("not-an-admin")
    try:
        with TestClient(app) as client:
            response = client.get("/health/azure")
        assert response.status_code == 403
        assert "This endpoint is restricted" in response.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_azure_health_endpoint_allows_allowlisted_admin_outside_development(monkeypatch):
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "auth_required", True)
    monkeypatch.setattr(settings, "azure_health_admin_subjects", "azure-admin")
    monkeypatch.setattr(Settings, "validate_auth_configuration", lambda self: None)
    monkeypatch.setattr(
        "app.main.get_azure_credential",
        lambda: type("Credential", (), {"get_token": lambda self, scope: object()})(),
    )
    monkeypatch.setattr(
        "app.main.check_azure_services",
        lambda: {
            "blob_storage": {"status": "healthy", "duration_ms": 1},
            "azure_ai_search": {"status": "healthy", "duration_ms": 1},
            "microsoft_foundry": {"status": "healthy", "duration_ms": 1},
            "postgresql": {"status": "healthy", "duration_ms": 1},
        },
    )
    app.dependency_overrides[require_principal] = lambda: Principal("azure-admin")
    try:
        with TestClient(app) as client:
            response = client.get("/health/azure")
        assert response.status_code == 200
        assert response.json()["status"] == "healthy"
    finally:
        app.dependency_overrides.clear()


def test_blob_health_check_verifies_existing_reports_container(monkeypatch):
    observed = {}

    class FakeContainer:
        def get_container_properties(self, **kwargs):
            observed["timeout"] = kwargs["timeout"]
            return {"name": "reports"}

    class FakeBlobService:
        def get_container_client(self, name):
            observed["container"] = name
            return FakeContainer()

    monkeypatch.setattr(settings, "storage_backend", "azure_blob")
    monkeypatch.setattr(blob_storage, "_get_blob_service", lambda container: FakeBlobService())

    blob_storage.check_container_access("reports", 2)

    assert observed == {"container": "reports", "timeout": 2}


def test_search_health_check_executes_and_consumes_search_request(monkeypatch):
    observed = {}

    class FakeSearchClient:
        def search(self, **kwargs):
            observed.update(kwargs)
            return iter([{"id": "existing-index-record"}])

    monkeypatch.setattr(settings, "search_backend", "azure_ai_search")
    monkeypatch.setattr(search_service, "_get_search_client", lambda: FakeSearchClient())

    search_service.check_index_access(2)

    assert observed == {
        "search_text": "*",
        "top": 1,
        "select": ["id"],
        "timeout": 2,
    }


def test_foundry_health_check_calls_configured_deployment_with_client_timeout(monkeypatch):
    observed = {}

    class FakeCompletions:
        def create(self, **kwargs):
            observed["request"] = kwargs
            return type("Response", (), {"choices": [object()]})()

    class FakeClient:
        def with_options(self, **kwargs):
            observed["options"] = kwargs
            return type(
                "Client",
                (),
                {"chat": type("Chat", (), {"completions": FakeCompletions()})()},
            )()

    monkeypatch.setattr(settings, "azure_foundry_endpoint", "https://foundry.example")
    monkeypatch.setattr(settings, "azure_foundry_chat_deployment", "openai--gpt-oss-120b")
    monkeypatch.setattr(azure_openai_model_gateway, "_get_openai_client", lambda: FakeClient())

    AzureOpenAIModelGateway().check_chat_deployment_access(
        settings.azure_foundry_chat_deployment,
        2,
    )

    assert observed["options"] == {"timeout": 2, "max_retries": 0}
    assert observed["request"]["model"] == "openai--gpt-oss-120b"
    assert observed["request"]["max_completion_tokens"] == 8


def test_postgres_health_check_executes_select_one_with_short_timeouts(monkeypatch):
    observed = {}

    class FakeCursor:
        def fetchone(self):
            return (1,)

    class FakeConnection:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def execute(self, query):
            observed["query"] = query
            return FakeCursor()

    def fake_open_connection(**kwargs):
        observed["connection"] = kwargs
        return FakeConnection()

    monkeypatch.setattr(postgres_repository, "open_postgres_connection", fake_open_connection)

    postgres_repository.check_postgres_access(2.5)

    assert observed["query"] == "SELECT 1"
    assert observed["connection"] == {
        "connect_timeout": 2,
        "statement_timeout_ms": 2500,
    }
