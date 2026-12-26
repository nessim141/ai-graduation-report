from pathlib import Path
from types import SimpleNamespace

from app.core.config import settings
from app.repositories import postgres_repository
from app.repositories.postgres_repository import PostgresRepository, create_repository
from app.services import azure_openai_model_gateway, blob_storage, search_service
from app.services.azure_openai_model_gateway import (
    AzureOpenAIModelGateway,
    ModelGatewayError,
)


def test_search_retrieval_uses_hybrid_queries_and_mandatory_document_filters(monkeypatch):
    observed = {"queries": [], "embeddings": []}

    class FakeSearchClient:
        def search(self, **kwargs):
            observed["queries"].append(kwargs)
            return [{
                "id": "chunk-1",
                "project_id": "project-1",
                "document_id": "document-1",
                "content": "Evidence",
                "page_number": 4,
                "page_end": 4,
                "section": "Architecture",
                "section_id": "section-1",
                "source_filename": "report.pdf",
                "@search.score": 0.9,
            }]

    monkeypatch.setattr(settings, "azure_search_endpoint", "https://search.example")
    monkeypatch.setattr(settings, "azure_search_top_k", 3)
    monkeypatch.setattr(search_service, "_get_search_client", lambda: FakeSearchClient())

    def fake_embeddings(texts):
        observed["embeddings"].append(texts)
        return [[0.1] * settings.azure_foundry_embedding_dimensions for _ in texts]

    class FakeGateway:
        def create_embeddings(self, texts):
            return fake_embeddings(texts)

    monkeypatch.setattr(search_service, "get_model_gateway", lambda: FakeGateway())

    results = search_service.retrieve_many(
        ["architecture", "deployment"],
        project_id="project-1",
        document_id="document-1",
    )

    assert observed["embeddings"] == [["architecture", "deployment"]]
    assert len(observed["queries"]) == 2
    for query in observed["queries"]:
        assert query["search_text"] in {"architecture", "deployment"}
        assert query["filter"] == "project_id eq 'project-1' and document_id eq 'document-1'"
        assert query["vector_queries"][0].fields == "content_vector"
        assert query["top"] == 3
        assert query["timeout"] == settings.azure_search_read_timeout_seconds
    assert results[0][0]["page_number"] == 4
    assert results[1][0]["chunk_id"] == "chunk-1"


def test_search_client_uses_a_longer_read_timeout_than_the_health_check(monkeypatch):
    observed = {}

    class FakeSearchClient:
        def __init__(self, **kwargs):
            observed.update(kwargs)

        def close(self):
            pass

    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "azure_managed_identity_client_id", "uami-client-id")
    monkeypatch.setattr(settings, "azure_search_auth_mode", "managed_identity")
    monkeypatch.setattr(settings, "azure_search_endpoint", "https://search.example")
    monkeypatch.setattr(settings, "azure_search_index_name", "index")
    monkeypatch.setattr(settings, "azure_search_connection_timeout_seconds", 120.0)
    monkeypatch.setattr(settings, "azure_search_read_timeout_seconds", 120.0)
    monkeypatch.setattr(search_service, "get_azure_credential", lambda: "credential")
    monkeypatch.setattr(search_service, "SearchClient", FakeSearchClient)
    search_service._get_search_client.cache_clear()

    try:
        search_service._get_search_client()
    finally:
        search_service.close_search_client()

    assert observed["connection_timeout"] == 120.0
    assert observed["read_timeout"] == 120.0
    assert observed["credential"] == "credential"


def test_search_indexing_uses_page_identifiers_and_embedding_vectors(monkeypatch):
    uploaded = []

    class FakeSearchClient:
        def upload_documents(self, documents):
            uploaded.extend(documents)
            return [SimpleNamespace(succeeded=True) for _ in documents]

    class FakeGateway:
        def create_embeddings(self, texts):
            return [[0.25] * 3072 for _ in texts]

    monkeypatch.setattr(search_service, "get_model_gateway", lambda: FakeGateway())
    monkeypatch.setattr(search_service, "_get_search_client", lambda: FakeSearchClient())

    count = search_service.index_document(
        project_id="project-1",
        document_id="document-1",
        filename="report.pdf",
        sections=[
            {"page": 1, "content": "first page evidence"},
            {"page": 2, "content": "second page evidence"},
        ],
    )

    assert count == 2
    assert [item["id"] for item in uploaded] == [
        "document-1-page-1-0",
        "document-1-page-2-0",
    ]
    assert all(len(item["content_vector"]) == 3072 for item in uploaded)


def test_blob_upload_targets_configured_private_container_and_overwrites(monkeypatch, tmp_path):
    observed = {}

    class FakeBlobClient:
        def upload_blob(self, source, **kwargs):
            observed["payload"] = source.read()
            observed["kwargs"] = kwargs

    class FakeBlobService:
        def get_blob_client(self, **kwargs):
            observed["target"] = kwargs
            return FakeBlobClient()

    monkeypatch.setattr(blob_storage, "_get_blob_service", lambda container: FakeBlobService())
    source = tmp_path / "source.docx"
    source.write_bytes(b"report bytes")

    blob_storage.upload_file("reports", "project/document/report.docx", source)

    assert observed["target"] == {"container": "reports", "blob": "project/document/report.docx"}
    assert observed["kwargs"]["overwrite"] is True
    assert observed["payload"] == b"report bytes"


def test_blob_upload_download_and_delete_preserve_service_operations(monkeypatch):
    observed = {"objects": {}}

    class FakeBlobClient:
        def __init__(self, blob_name):
            self.blob_name = blob_name

        def upload_blob(self, data, **kwargs):
            observed["objects"][self.blob_name] = data

        def download_blob(self):
            payload = observed["objects"][self.blob_name]
            return SimpleNamespace(readall=lambda: payload)

        def delete_blob(self, **kwargs):
            observed["objects"].pop(self.blob_name)
            observed["delete_kwargs"] = kwargs

    class FakeBlobService:
        def get_blob_client(self, *, container, blob):
            observed["container"] = container
            return FakeBlobClient(blob)

    monkeypatch.setattr(blob_storage, "_get_blob_service", lambda container: FakeBlobService())

    blob_storage.upload_bytes("presentations", "project/output.pptx", b"presentation", "application/test")
    downloaded = blob_storage.download_bytes("presentations", "project/output.pptx")
    blob_storage.delete_blob("presentations", "project/output.pptx")

    assert downloaded == b"presentation"
    assert observed["container"] == "presentations"
    assert observed["objects"] == {}
    assert observed["delete_kwargs"] == {"delete_snapshots": "include"}


def test_postgres_connection_uses_development_password_and_requires_tls(monkeypatch):
    observed = {}

    def fake_connect(**kwargs):
        observed["connect"] = kwargs
        return object()

    monkeypatch.setattr(settings, "app_env", "development")
    monkeypatch.setattr(settings, "azure_postgres_host", "postgres.example")
    monkeypatch.setattr(settings, "azure_postgres_user", "mapped-entra-user")
    monkeypatch.setattr(settings, "azure_postgres_password", "development-password")
    monkeypatch.setattr(postgres_repository.psycopg, "connect", fake_connect)

    postgres_repository.open_postgres_connection(connect_timeout=3, statement_timeout_ms=3000)

    assert observed["connect"]["password"] == "development-password"
    assert observed["connect"]["sslmode"] == "require"
    assert observed["connect"]["dbname"] == settings.azure_postgres_database
    assert observed["connect"]["connect_timeout"] == 3
    assert observed["connect"]["options"] == "-c statement_timeout=3000"
    assert "password" not in observed["connect"]["host"]


def test_postgres_production_connection_reads_password_from_key_vault(monkeypatch):
    observed = {}

    def fake_connect(**kwargs):
        observed.update(kwargs)
        return object()

    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "azure_managed_identity_client_id", "uami-client-id")
    monkeypatch.setattr(settings, "azure_postgres_host", "postgres.example")
    monkeypatch.setattr(settings, "azure_postgres_user", "application-user")
    monkeypatch.setattr(settings, "azure_postgres_password", None)
    monkeypatch.setattr(settings, "azure_postgres_password_secret_name", "pg-password")
    def fake_get_secret(name):
        observed["secret_name"] = name
        return "vault-password"

    monkeypatch.setattr(postgres_repository, "get_key_vault_secret", fake_get_secret)
    monkeypatch.setattr(postgres_repository.psycopg, "connect", fake_connect)

    postgres_repository.open_postgres_connection()

    assert observed["secret_name"] == "pg-password"
    assert observed["password"] == "vault-password"
    assert observed["sslmode"] == "require"


def test_repository_factory_selects_postgres_when_configured(monkeypatch):
    monkeypatch.setattr(settings, "database_backend", "postgres")

    assert isinstance(create_repository(), PostgresRepository)


def test_postgres_pool_uses_configured_bounds_tls_and_app_credentials(monkeypatch):
    observed = {}

    class FakePool:
        def __init__(self, **kwargs):
            observed["init"] = kwargs

        def open(self, **kwargs):
            observed["open"] = kwargs

        def close(self):
            observed["closed"] = True

    monkeypatch.setattr(settings, "app_env", "development")
    monkeypatch.setattr(settings, "azure_postgres_host", "postgres.example")
    monkeypatch.setattr(settings, "azure_postgres_user", "application-user")
    monkeypatch.setattr(settings, "azure_postgres_password", "unit-test-placeholder")
    monkeypatch.setattr(settings, "azure_postgres_pool_min_size", 2)
    monkeypatch.setattr(settings, "azure_postgres_pool_max_size", 6)
    monkeypatch.setattr(postgres_repository, "ConnectionPool", FakePool)
    postgres_repository.close_postgres_pool()

    pool = postgres_repository.get_postgres_pool()
    postgres_repository.close_postgres_pool()

    assert isinstance(pool, FakePool)
    assert observed["init"]["min_size"] == 2
    assert observed["init"]["max_size"] == 6
    assert observed["init"]["kwargs"]["sslmode"] == "require"
    assert observed["init"]["kwargs"]["password"] == "unit-test-placeholder"
    assert observed["init"]["kwargs"]["autocommit"] is True
    assert observed["open"]["wait"] is True
    assert observed["closed"] is True


def test_postgres_migration_connection_uses_separate_migration_identity(monkeypatch):
    observed = {}

    def fake_connect(**kwargs):
        observed.update(kwargs)
        return object()

    monkeypatch.setattr(settings, "azure_postgres_host", "postgres.example")
    monkeypatch.setattr(settings, "azure_postgres_migration_user", "migration-user")
    monkeypatch.setattr(settings, "azure_postgres_migration_password", "migration-test-placeholder")
    monkeypatch.setattr(postgres_repository.psycopg, "connect", fake_connect)

    postgres_repository.open_postgres_connection(migration=True)

    assert observed["user"] == "migration-user"
    assert observed["password"] == "migration-test-placeholder"
    assert observed["sslmode"] == "require"


def test_foundry_chat_uses_configured_model_deployment_and_json_mode(monkeypatch):
    observed = {}

    class FakeChat:
        class completions:
            @staticmethod
            def create(**kwargs):
                observed.update(kwargs)
                return SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok":true}'))]
                )

    monkeypatch.setattr(
        azure_openai_model_gateway,
        "_get_openai_client",
        lambda: SimpleNamespace(chat=FakeChat()),
    )

    result = AzureOpenAIModelGateway().chat_completion_json(
        "system",
        "payload",
        "openai--gpt-oss-120b",
    )

    assert result == '{"ok":true}'
    assert observed["model"] == "openai--gpt-oss-120b"
    assert observed["response_format"] == {"type": "json_object"}


def test_foundry_chat_can_select_a_role_specific_deployment(monkeypatch):
    observed = {}

    class FakeChat:
        class completions:
            @staticmethod
            def create(**kwargs):
                observed.update(kwargs)
                return SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok":true}'))]
                )

    monkeypatch.setattr(
        azure_openai_model_gateway,
        "_get_openai_client",
        lambda: SimpleNamespace(chat=FakeChat()),
    )

    result = AzureOpenAIModelGateway().chat_completion_json(
        "system",
        "payload",
        deployment="gpt-4.1-mini",
    )

    assert result == '{"ok":true}'
    assert observed["model"] == "gpt-4.1-mini"


def test_model_gateway_maps_provider_failures_without_exposing_provider_details(monkeypatch):
    from openai import OpenAIError

    class FakeCompletions:
        def create(self, **kwargs):
            raise OpenAIError("sensitive provider response")

    class FakeClient:
        chat = SimpleNamespace(completions=FakeCompletions())

    monkeypatch.setattr(azure_openai_model_gateway, "_get_openai_client", lambda: FakeClient())

    try:
        AzureOpenAIModelGateway().chat_completion_json("system", "payload", "chat-deployment")
    except ModelGatewayError as exc:
        assert exc.code == "provider_request_failed"
        assert exc.deployment == "chat-deployment"
        assert exc.retryable is False
        assert "sensitive provider response" not in str(exc)
    else:
        raise AssertionError("Provider errors must be mapped to structured gateway errors.")


def test_foundry_embeddings_request_and_validate_configured_dimensions(monkeypatch):
    observed = {}

    class FakeEmbeddings:
        @staticmethod
        def create(**kwargs):
            observed.update(kwargs)
            return SimpleNamespace(data=[
                SimpleNamespace(index=1, embedding=[0.2, 0.3]),
                SimpleNamespace(index=0, embedding=[0.1, 0.2]),
            ])

    monkeypatch.setattr(settings, "azure_foundry_embedding_deployment", "text-embedding-3-large")
    monkeypatch.setattr(settings, "azure_foundry_embedding_dimensions", 2)
    monkeypatch.setattr(
        azure_openai_model_gateway,
        "_get_openai_client",
        lambda: SimpleNamespace(embeddings=FakeEmbeddings()),
    )

    vectors = AzureOpenAIModelGateway().create_embeddings(["first", "second"])

    assert observed["model"] == "text-embedding-3-large"
    assert observed["dimensions"] == 2
    assert vectors == [[0.1, 0.2], [0.2, 0.3]]


def test_foundry_secret_mode_uses_openai_v1_endpoint_without_logging_key(monkeypatch):
    observed = {}

    class FakeOpenAI:
        def __init__(self, **kwargs):
            observed.update(kwargs)

    monkeypatch.setattr(settings, "app_env", "development")
    monkeypatch.setattr(settings, "azure_foundry_endpoint", "https://foundry.example/api/projects/project-1")
    monkeypatch.setattr(settings, "azure_foundry_api_key", "test-only-key")
    monkeypatch.setattr(azure_openai_model_gateway, "OpenAI", FakeOpenAI)
    azure_openai_model_gateway._get_openai_client.cache_clear()
    try:
        azure_openai_model_gateway._get_openai_client()
    finally:
        azure_openai_model_gateway._get_openai_client.cache_clear()

    assert observed["api_key"] == "test-only-key"
    assert observed["base_url"] == "https://foundry.example/openai/v1/"
    assert observed["timeout"] == settings.azure_foundry_timeout_seconds
    assert observed["max_retries"] == settings.azure_foundry_max_retries


def test_foundry_production_api_key_is_retrieved_from_key_vault(monkeypatch):
    observed = {}

    class FakeOpenAI:
        def __init__(self, **kwargs):
            observed.update(kwargs)

        def close(self):
            pass

    def fake_get_secret(name):
        observed["secret_name"] = name
        return "key-vault-api-key"

    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "azure_managed_identity_client_id", "uami-client-id")
    monkeypatch.setattr(settings, "azure_foundry_endpoint", "https://foundry.example/api/projects/project-1")
    monkeypatch.setattr(settings, "azure_foundry_api_key", None)
    monkeypatch.setattr(settings, "azure_foundry_api_key_secret_name", "foundry-key")
    monkeypatch.setattr(azure_openai_model_gateway, "get_key_vault_secret", fake_get_secret)
    monkeypatch.setattr(azure_openai_model_gateway, "OpenAI", FakeOpenAI)
    azure_openai_model_gateway._get_openai_client.cache_clear()
    try:
        azure_openai_model_gateway._get_openai_client()
    finally:
        azure_openai_model_gateway._get_openai_client.cache_clear()

    assert observed["secret_name"] == "foundry-key"
    assert observed["api_key"] == "key-vault-api-key"
    assert observed["base_url"] == "https://foundry.example/openai/v1/"


def test_blob_sas_clients_use_distinct_container_tokens(monkeypatch):
    observed = []

    class FakeBlobService:
        def __init__(self, **kwargs):
            observed.append(kwargs)

        def close(self):
            pass

    monkeypatch.setattr(settings, "app_env", "development")
    monkeypatch.setattr(settings, "azure_storage_auth_mode", "sas")
    monkeypatch.setattr(settings, "azure_storage_account_url", "https://storage.example/")
    monkeypatch.setattr(settings, "azure_storage_reports_sas", "?sv=report-test")
    monkeypatch.setattr(settings, "azure_storage_assets_sas", "sv=assets-test")
    monkeypatch.setattr(blob_storage, "BlobServiceClient", FakeBlobService)
    blob_storage.close_blob_client()
    try:
        blob_storage._get_blob_service(settings.azure_storage_container_reports)
        blob_storage._get_blob_service(settings.azure_storage_container_assets)
    finally:
        blob_storage.close_blob_client()

    assert [client["credential"] for client in observed] == ["sv=report-test", "sv=assets-test"]
    assert all(client["account_url"] == "https://storage.example/" for client in observed)
    assert all(
        client["connection_timeout"] == settings.azure_storage_timeout_seconds
        and client["read_timeout"] == settings.azure_storage_timeout_seconds
        for client in observed
    )


def test_production_blob_client_uses_managed_identity(monkeypatch):
    observed = {}
    credential = object()

    class FakeBlobService:
        def __init__(self, **kwargs):
            observed.update(kwargs)

        def close(self):
            pass

    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "azure_managed_identity_client_id", "uami-client-id")
    monkeypatch.setattr(settings, "azure_storage_auth_mode", "managed_identity")
    monkeypatch.setattr(settings, "azure_storage_account_url", "https://storage.example/")
    monkeypatch.setattr(blob_storage, "get_azure_credential", lambda: credential)
    monkeypatch.setattr(blob_storage, "BlobServiceClient", FakeBlobService)
    blob_storage.close_blob_client()
    try:
        blob_storage._get_blob_service(settings.azure_storage_container_reports)
    finally:
        blob_storage.close_blob_client()

    assert observed["credential"] is credential
    assert observed["account_url"] == "https://storage.example/"


def test_search_schema_inspection_is_read_only_and_checks_vector_dimensions(monkeypatch):
    observed = {}

    fields = [
        SimpleNamespace(name="id", key=True),
        SimpleNamespace(name="project_id", filterable=True),
        SimpleNamespace(name="document_id", filterable=True),
        SimpleNamespace(name="content", searchable=True),
        SimpleNamespace(name="content_vector", vector_search_dimensions=3072),
        *[
            SimpleNamespace(name=name)
            for name in (
                "page_number",
                "page_end",
                "chapter",
                "section",
                "section_id",
                "chunk_index",
                "source_filename",
            )
        ],
    ]

    class FakeIndexClient:
        def __init__(self, **kwargs):
            observed["init"] = kwargs

        def get_index(self, name, **kwargs):
            observed["get_index"] = (name, kwargs)
            return SimpleNamespace(fields=fields)

        def close(self):
            observed["closed"] = True

    monkeypatch.setattr(settings, "azure_search_endpoint", "https://search.example")
    monkeypatch.setattr(search_service, "SearchIndexClient", FakeIndexClient)

    result = search_service.inspect_index_schema(timeout=3)

    assert result == {"valid": True, "issues": []}
    assert observed["get_index"] == (
        settings.azure_search_index_name,
        {"timeout": 3},
    )
    assert observed["closed"] is True
    assert "create_index" not in observed
    fields[4].vector_search_dimensions = 1536
    assert search_service.inspect_index_schema(timeout=3) == {
        "valid": False,
        "issues": [
            "The content_vector field dimensions must match the configured embedding dimensions."
        ],
    }
