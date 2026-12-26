import logging
import time
from concurrent.futures import Future, ThreadPoolExecutor, wait
from typing import Callable

from app.core.config import settings
from app.repositories.postgres_repository import check_postgres_access
from app.services import blob_storage, search_service
from app.services.model_gateway import get_model_gateway

logger = logging.getLogger(__name__)
_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="azure-health")


def _check_service(
    service: str,
    operation: Callable[[float], None],
    timeout: float,
) -> tuple[str, dict[str, int | str]]:
    started_at = time.monotonic()
    try:
        operation(timeout)
        status = "healthy"
    except Exception:
        status = "unhealthy"
    elapsed_ms = int((time.monotonic() - started_at) * 1000)
    return service, {"status": status, "duration_ms": elapsed_ms}


def check_azure_services() -> dict[str, dict[str, int | str]]:
    timeout = settings.azure_health_check_timeout_seconds
    try:
        settings.validate_auth_configuration()
        configuration_status = "healthy"
    except ValueError as exc:
        configuration_status = "unhealthy"
        logger.warning(
            "Azure integration configuration is incomplete",
            extra={"integration": "azure_configuration", "error_type": type(exc).__name__},
        )

    checks: dict[str, Callable[[float], None]] = {
        "blob_storage": lambda request_timeout: blob_storage.check_container_access(
            settings.azure_storage_container_reports,
            request_timeout,
        ),
        "azure_ai_search": search_service.check_index_access,
        "microsoft_foundry": lambda request_timeout: get_model_gateway().check_chat_deployment_access(
            settings.azure_foundry_chat_deployment,
            request_timeout,
        ),
        "postgresql": check_postgres_access,
    }
    futures: dict[Future, str] = {
        _executor.submit(_check_service, name, operation, timeout): name
        for name, operation in checks.items()
    }
    completed, pending = wait(futures, timeout=timeout)
    results: dict[str, dict[str, int | str]] = {
        "application_insights": {
            "status": "configured" if settings.applicationinsights_connection_string else "unconfigured",
            "duration_ms": 0,
        },
        "azure_configuration": {"status": configuration_status, "duration_ms": 0},
    }
    for future in completed:
        try:
            service, result = future.result()
        except Exception:
            service = futures[future]
            result = {"status": "unhealthy", "duration_ms": 0}
            logger.warning(
                "Azure connectivity check worker failed",
                extra={"integration": service, "operation": "health_check", "status_code": 503},
            )
        results[service] = result
        if result["status"] == "healthy":
            logger.info(
                "Azure connectivity check passed",
                extra={"integration": service, "operation": "health_check", "status_code": 200},
            )
        elif result["status"] != "unhealthy":
            logger.warning(
                "Azure connectivity check failed",
                extra={"integration": service, "operation": "health_check", "status_code": 503},
            )
    for future in pending:
        service = futures[future]
        future.cancel()
        results[service] = {
            "status": "timeout",
            "duration_ms": int(timeout * 1000),
        }
        logger.warning(
            "Azure connectivity check timed out",
            extra={"integration": service, "operation": "health_check", "status_code": 504},
        )
    return results
