from functools import lru_cache

from azure.core.credentials import TokenCredential
from azure.identity import AzureCliCredential, ManagedIdentityCredential
from azure.keyvault.secrets import SecretClient

from app.core.config import settings


@lru_cache(maxsize=1)
def get_azure_credential() -> TokenCredential:
    if settings.app_env == "development":
        return AzureCliCredential()
    if (
        not settings.azure_managed_identity_client_id
        or not settings.azure_managed_identity_client_id.strip()
    ):
        raise ValueError(
            "AZURE_MANAGED_IDENTITY_CLIENT_ID is required in production."
        )
    return ManagedIdentityCredential(
        client_id=settings.azure_managed_identity_client_id.strip(),
    )


@lru_cache(maxsize=1)
def _get_key_vault_client() -> SecretClient:
    if settings.app_env != "production":
        raise ValueError("Azure Key Vault secrets are only available in production.")
    return SecretClient(
        vault_url=settings.azure_key_vault_url,
        credential=get_azure_credential(),
    )


def get_key_vault_secret(secret_name: str) -> str:
    if not secret_name.strip():
        raise ValueError("A Key Vault secret name must be configured.")
    value = _get_key_vault_client().get_secret(secret_name).value
    if not value:
        raise ValueError(f"Key Vault secret {secret_name!r} has no value.")
    return value


def close_azure_identity_clients() -> None:
    if _get_key_vault_client.cache_info().currsize:
        _get_key_vault_client().close()
        _get_key_vault_client.cache_clear()
    if get_azure_credential.cache_info().currsize:
        get_azure_credential().close()
        get_azure_credential.cache_clear()
