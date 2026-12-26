import logging
from functools import lru_cache
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from azure.core.exceptions import AzureError
from openai import (
    APIConnectionError,
    APITimeoutError,
    InternalServerError,
    OpenAI,
    OpenAIError,
    RateLimitError,
)

from app.core.azure_identity import get_azure_credential
from app.core.config import settings
from app.core.telemetry import integration_span
from app.services.azure_errors import AzureIntegrationError

logger = logging.getLogger(__name__)


class ModelGatewayError(AzureIntegrationError):
    def __init__(
        self,
        message: str,
        *,
        code: str,
        deployment: str | None = None,
        retryable: bool = False,
    ):
        super().__init__("model_gateway", message)
        self.code = code
        self.deployment = deployment
        self.retryable = retryable
        self.status_code = 503 if retryable else 502


def _client_error(exc: Exception, operation: str, deployment: str | None):
    status_code = getattr(exc, "status_code", None)
    if isinstance(exc, (APITimeoutError,)):
        code = "provider_timeout"
    elif isinstance(exc, APIConnectionError):
        code = "provider_connection_error"
    elif isinstance(exc, RateLimitError) or status_code == 429:
        code = "provider_rate_limited"
    elif isinstance(exc, InternalServerError) or (status_code is not None and status_code >= 500):
        code = "provider_unavailable"
    else:
        code = "provider_request_failed"
    retryable = code in {
        "provider_timeout",
        "provider_connection_error",
        "provider_rate_limited",
        "provider_unavailable",
    }
    logger.error(
        "Azure OpenAI gateway operation failed",
        extra={
            "integration": "model_gateway",
            "operation": operation,
            "model.deployment": deployment or "",
            "error_type": type(exc).__name__,
            "error_code": code,
            "retryable": retryable,
            "provider_status_code": status_code,
            "exception_message": str(exc),
        },
        exc_info=(type(exc), exc, exc.__traceback__),
    )
    return ModelGatewayError(
        "The Azure OpenAI model request failed.",
        code=code,
        deployment=deployment,
        retryable=retryable,
    )


@lru_cache(maxsize=1)
def _get_project_client():
    if settings.azure_auth_mode == "secrets":
        raise ModelGatewayError(
            "The configured credential mode uses an API key rather than a project client.",
            code="invalid_client_mode",
        )
    try:
        from azure.ai.projects import AIProjectClient

        return AIProjectClient(
            endpoint=settings.azure_foundry_endpoint,
            credential=get_azure_credential(),
        )
    except (AzureError, ValueError) as exc:
        raise _client_error(exc, "initialize_project_client", None) from exc


@lru_cache(maxsize=1)
def _get_openai_client():
    if not settings.azure_foundry_endpoint:
        raise ModelGatewayError(
            "Microsoft Foundry is not configured.",
            code="missing_endpoint",
        )
    try:
        settings.validate_foundry_auth_configuration()
        if settings.azure_auth_mode == "secrets":
            parsed = urlsplit(settings.azure_foundry_endpoint)
            path = parsed.path.rstrip("/")
            project_marker = "/api/projects/"
            if project_marker in path:
                path = path.split(project_marker, 1)[0]
            if not path.endswith("/openai/v1"):
                path = f"{path}/openai/v1"
            base_url = urlunsplit((parsed.scheme, parsed.netloc, f"{path}/", "", ""))
            return OpenAI(
                api_key=settings.azure_foundry_api_key,
                base_url=base_url,
                timeout=settings.azure_foundry_timeout_seconds,
                max_retries=settings.azure_foundry_max_retries,
            )
        return _get_project_client().get_openai_client().with_options(
            timeout=settings.azure_foundry_timeout_seconds,
            max_retries=settings.azure_foundry_max_retries,
        )
    except AzureIntegrationError:
        raise
    except (AzureError, OpenAIError, ValueError) as exc:
        raise _client_error(exc, "initialize_openai_client", None) from exc


class AzureOpenAIModelGateway:
    def chat_completion_json(
        self,
        system_prompt: str,
        user_prompt: str,
        deployment: str,
    ) -> str:
        deployment_name = deployment.strip()
        if not deployment_name:
            raise ModelGatewayError(
                "A chat deployment name is required.",
                code="missing_deployment",
            )
        try:
            with integration_span(
                "model_gateway.chat_completion",
                "model_gateway",
                {
                    "model.provider": "azure_openai",
                    "model.deployment": deployment_name,
                    "model.operation": "chat_completion",
                },
            ) as span:
                response = _get_openai_client().chat.completions.create(
                    model=deployment_name,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    response_format={"type": "json_object"},
                )
                self._record_usage(span, getattr(response, "usage", None))
        except (AzureError, OpenAIError) as exc:
            raise _client_error(exc, "chat_completion", deployment_name) from exc

        choices = getattr(response, "choices", None)
        message = getattr(choices[0], "message", None) if choices else None
        content = getattr(message, "content", None)
        if not isinstance(content, str) or not content.strip():
            raise ModelGatewayError(
                "The Azure OpenAI deployment returned an empty response.",
                code="empty_model_response",
                deployment=deployment_name,
            )
        return content

    def create_embeddings(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        deployment_name = settings.azure_foundry_embedding_deployment.strip()
        dimensions = settings.azure_foundry_embedding_dimensions
        if not deployment_name:
            raise ModelGatewayError(
                "An embedding deployment name is required.",
                code="missing_embedding_deployment",
            )
        try:
            with integration_span(
                "model_gateway.embeddings",
                "model_gateway",
                {
                    "model.provider": "azure_openai",
                    "model.deployment": deployment_name,
                    "model.operation": "embeddings",
                    "embedding.input_count": len(texts),
                    "embedding.dimensions": dimensions,
                },
            ) as span:
                response = _get_openai_client().embeddings.create(
                    model=deployment_name,
                    input=texts,
                    dimensions=dimensions,
                )
                self._record_usage(span, getattr(response, "usage", None))
        except (AzureError, OpenAIError) as exc:
            raise _client_error(exc, "embeddings", deployment_name) from exc

        data = getattr(response, "data", None) or []
        embeddings = [
            item.embedding
            for item in sorted(data, key=lambda item: item.index)
        ]
        if len(embeddings) != len(texts) or any(
            len(embedding) != dimensions for embedding in embeddings
        ):
            raise ModelGatewayError(
                "The embedding response did not match the configured vector dimensions.",
                code="invalid_embedding_dimensions",
                deployment=deployment_name,
            )
        return embeddings

    def check_chat_deployment_access(self, deployment: str, timeout: float) -> None:
        deployment_name = deployment.strip()
        if not deployment_name:
            raise ModelGatewayError(
                "A chat deployment name is required.",
                code="missing_deployment",
            )
        try:
            with integration_span(
                "model_gateway.health_check",
                "model_gateway",
                {
                    "model.provider": "azure_openai",
                    "model.deployment": deployment_name,
                    "model.operation": "health_check",
                },
            ):
                response = _get_openai_client().with_options(
                    timeout=timeout,
                    max_retries=0,
                ).chat.completions.create(
                    model=deployment_name,
                    messages=[{"role": "user", "content": "Reply with OK."}],
                    max_completion_tokens=8,
                )
        except (AzureError, OpenAIError) as exc:
            raise _client_error(exc, "health_check", deployment_name) from exc
        if not getattr(response, "choices", None):
            raise ModelGatewayError(
                "The Azure OpenAI deployment returned no completion choices.",
                code="empty_health_check_response",
                deployment=deployment_name,
            )

    def close(self) -> None:
        if _get_openai_client.cache_info().currsize:
            client = _get_openai_client()
            if settings.azure_auth_mode == "secrets":
                client.close()
            _get_openai_client.cache_clear()
        if _get_project_client.cache_info().currsize:
            _get_project_client().close()
            _get_project_client.cache_clear()

    @staticmethod
    def _record_usage(span: Any, usage: Any) -> None:
        if span is None or usage is None:
            return
        prompt_tokens = getattr(usage, "prompt_tokens", None)
        if prompt_tokens is None:
            prompt_tokens = getattr(usage, "input_tokens", None)
        completion_tokens = getattr(usage, "completion_tokens", None)
        if completion_tokens is None:
            completion_tokens = getattr(usage, "output_tokens", None)
        if prompt_tokens is not None:
            span.set_attribute("model.input_tokens", prompt_tokens)
        if completion_tokens is not None:
            span.set_attribute("model.output_tokens", completion_tokens)
