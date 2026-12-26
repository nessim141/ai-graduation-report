import asyncio
from types import SimpleNamespace

import pytest

from app.core import azure_identity
from app.core.config import Settings, settings


def test_development_uses_azure_cli_credential(monkeypatch):
    observed = {}

    class FakeAzureCliCredential:
        def __init__(self):
            observed["credential"] = "azure_cli"

    monkeypatch.setattr(settings, "app_env", "development")
    monkeypatch.setattr(azure_identity, "AzureCliCredential", FakeAzureCliCredential)
    azure_identity.get_azure_credential.cache_clear()
    try:
        azure_identity.get_azure_credential()
    finally:
        azure_identity.get_azure_credential.cache_clear()

    assert observed == {"credential": "azure_cli"}


def test_production_uses_only_the_configured_user_assigned_identity(monkeypatch):
    observed = {}

    class FakeManagedIdentityCredential:
        def __init__(self, **kwargs):
            observed.update(kwargs)

        def close(self):
            pass

    def unexpected_cli_credential():
        raise AssertionError("Production must never attempt Azure CLI authentication.")

    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "azure_managed_identity_client_id", "uami-client-id")
    monkeypatch.setattr(azure_identity, "ManagedIdentityCredential", FakeManagedIdentityCredential)
    monkeypatch.setattr(azure_identity, "AzureCliCredential", unexpected_cli_credential)
    azure_identity.get_azure_credential.cache_clear()
    try:
        azure_identity.get_azure_credential()
    finally:
        azure_identity.get_azure_credential.cache_clear()

    assert observed == {"client_id": "uami-client-id"}


def test_production_key_vault_uses_managed_identity(monkeypatch):
    observed = {}
    credential = object()

    class FakeSecretClient:
        def __init__(self, *, vault_url, credential):
            observed["vault_url"] = vault_url
            observed["credential"] = credential

        def get_secret(self, name):
            observed["secret_name"] = name
            return SimpleNamespace(value="secret-value")

        def close(self):
            pass

    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "azure_key_vault_url", "https://vault.example/")
    monkeypatch.setattr(azure_identity, "SecretClient", FakeSecretClient)
    monkeypatch.setattr(azure_identity, "get_azure_credential", lambda: credential)
    azure_identity._get_key_vault_client.cache_clear()
    try:
        result = azure_identity.get_key_vault_secret("production-secret")
    finally:
        azure_identity._get_key_vault_client.cache_clear()

    assert result == "secret-value"
    assert observed == {
        "vault_url": "https://vault.example/",
        "credential": credential,
        "secret_name": "production-secret",
    }


def test_key_vault_secret_retrieval_is_production_only(monkeypatch):
    monkeypatch.setattr(settings, "app_env", "development")
    azure_identity._get_key_vault_client.cache_clear()

    with pytest.raises(ValueError, match="only available in production"):
        azure_identity.get_key_vault_secret("dev-secret")

    azure_identity._get_key_vault_client.cache_clear()


def test_production_startup_fails_when_managed_identity_cannot_get_a_token(monkeypatch):
    from app.main import app, lifespan

    class UnavailableManagedIdentity:
        def get_token(self, scope):
            raise RuntimeError("Managed identity is unavailable.")

    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(Settings, "validate_auth_configuration", lambda self: None)
    monkeypatch.setattr(
        "app.main.get_azure_credential",
        lambda: UnavailableManagedIdentity(),
    )

    async def start_application():
        async with lifespan(app):
            pass

    with pytest.raises(RuntimeError, match="Managed identity is unavailable"):
        asyncio.run(start_application())
