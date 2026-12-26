from functools import lru_cache

from azure.identity import DefaultAzureCredential

from app.core.config import settings


@lru_cache(maxsize=1)
def get_azure_credential() -> DefaultAzureCredential:
    return DefaultAzureCredential(
        managed_identity_client_id=settings.azure_managed_identity_client_id or None,
    )
