import logging
import mimetypes
from pathlib import Path
from threading import RLock

from azure.core.exceptions import AzureError, ResourceNotFoundError
from azure.storage.blob import BlobServiceClient, ContentSettings

from app.core.azure_identity import get_azure_credential
from app.core.config import settings
from app.core.telemetry import integration_span
from app.services.azure_errors import AzureIntegrationError

logger = logging.getLogger(__name__)
_blob_services: dict[str, BlobServiceClient] = {}
_blob_services_lock = RLock()


class BlobObjectNotFound(AzureIntegrationError):
    status_code = 404


def is_configured() -> bool:
    return settings.storage_backend == "azure_blob"


def _get_blob_service(container: str) -> BlobServiceClient:
    with _blob_services_lock:
        existing = _blob_services.get(container)
        if existing:
            return existing
        account_url = settings.azure_storage_account_url
        if not account_url and settings.azure_storage_account:
            account_url = f"https://{settings.azure_storage_account}.blob.core.windows.net/"
        if not account_url:
            raise AzureIntegrationError("blob_storage", "Azure Blob Storage is not configured.")
        try:
            if settings.app_env == "development":
                settings.validate_blob_auth_configuration(container)
                sas_by_container = {
                    settings.azure_storage_container_reports: settings.azure_storage_reports_sas,
                    settings.azure_storage_container_assets: settings.azure_storage_assets_sas,
                    settings.azure_storage_container_outputs: settings.azure_storage_presentations_sas,
                }
                credential = (sas_by_container[container] or "").lstrip("?")
            else:
                settings.validate_blob_auth_configuration(container)
                credential = get_azure_credential()
            client = BlobServiceClient(
                account_url=account_url,
                credential=credential,
                connection_timeout=settings.azure_storage_timeout_seconds,
                read_timeout=settings.azure_storage_timeout_seconds,
            )
            _blob_services[container] = client
            return client
        except (AzureError, ValueError, KeyError) as exc:
            logger.error(
                "Could not initialize Azure Blob Storage client",
                extra={"integration": "azure_blob_storage", "error_type": type(exc).__name__},
            )
            raise AzureIntegrationError("blob_storage", "Could not initialize Azure Blob Storage.") from exc


def _get_blob_client(container: str, blob_name: str):
    return _get_blob_service(container).get_blob_client(container=container, blob=blob_name)


def upload_file(container: str, blob_name: str, path: Path) -> None:
    content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    try:
        with integration_span(
            "azure_blob.upload",
            "azure_blob_storage",
            {"blob.container": container, "blob.name": blob_name},
        ):
            with path.open("rb") as source:
                _get_blob_client(container, blob_name).upload_blob(
                    source,
                    overwrite=True,
                    content_settings=ContentSettings(content_type=content_type),
                )
    except AzureError as exc:
        logger.error(
            "Azure Blob Storage upload failed",
            extra={"integration": "azure_blob_storage", "operation": "upload", "error_type": type(exc).__name__},
        )
        raise AzureIntegrationError("blob_storage", "Could not store the file in Azure Blob Storage.") from exc


def upload_bytes(container: str, blob_name: str, data: bytes, content_type: str) -> None:
    try:
        with integration_span(
            "azure_blob.upload_asset",
            "azure_blob_storage",
            {"blob.container": container, "blob.name": blob_name, "blob.content_type": content_type},
        ):
            _get_blob_client(container, blob_name).upload_blob(
                data,
                overwrite=True,
                content_settings=ContentSettings(content_type=content_type),
            )
    except AzureError as exc:
        logger.error(
            "Azure Blob Storage asset upload failed",
            extra={"integration": "azure_blob_storage", "operation": "upload", "error_type": type(exc).__name__},
        )
        raise AzureIntegrationError("blob_storage", "Could not store the extracted asset in Azure Blob Storage.") from exc


def download_bytes(container: str, blob_name: str) -> bytes:
    try:
        with integration_span(
            "azure_blob.download",
            "azure_blob_storage",
            {"blob.container": container, "blob.name": blob_name},
        ):
            return _get_blob_client(container, blob_name).download_blob().readall()
    except ResourceNotFoundError as exc:
        raise BlobObjectNotFound("blob_storage", "The requested presentation was not found.") from exc
    except AzureError as exc:
        logger.error(
            "Azure Blob Storage download failed",
            extra={"integration": "azure_blob_storage", "operation": "download", "error_type": type(exc).__name__},
        )
        raise AzureIntegrationError("blob_storage", "Could not retrieve the file from Azure Blob Storage.") from exc


def delete_blob(container: str, blob_name: str) -> None:
    try:
        _get_blob_client(container, blob_name).delete_blob(delete_snapshots="include")
    except AzureError as exc:
        logger.error(
            "Azure Blob Storage cleanup failed",
            extra={"integration": "azure_blob_storage", "operation": "delete", "error_type": type(exc).__name__},
        )
        raise AzureIntegrationError("blob_storage", "Could not remove the incomplete Azure Blob Storage object.") from exc


def close_blob_client() -> None:
    with _blob_services_lock:
        services = list(_blob_services.values())
        _blob_services.clear()
    for service in services:
        service.close()


def check_container_access(container: str, timeout: float) -> None:
    if not is_configured():
        raise AzureIntegrationError("blob_storage", "Azure Blob Storage is not selected.")
    properties = _get_blob_service(container).get_container_client(container).get_container_properties(timeout=timeout)
    if properties is None:
        raise AzureIntegrationError("blob_storage", "The configured Blob container was not found.")
