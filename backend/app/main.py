import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import router
from app.core.azure_identity import close_azure_identity_clients, get_azure_credential
from app.core.config import settings
from app.core.structured_logging import configure_structured_logging
from app.core.auth import Principal, require_principal
from app.core.rate_limit import RequestRateLimitMiddleware
from app.services.azure_health import check_azure_services
from app.services.azure_errors import AzureIntegrationError
from app.services.azure_openai_model_gateway import ModelGatewayError
from app.services.blob_storage import close_blob_client
from app.services.model_gateway import close_model_gateway
from app.repositories.postgres_repository import close_postgres_pool

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        settings.validate_auth_configuration()
        if settings.app_env == "production":
            get_azure_credential().get_token("https://vault.azure.net/.default")
        configure_structured_logging()
        if settings.applicationinsights_connection_string:
            from azure.monitor.opentelemetry import configure_azure_monitor
            from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

            configure_azure_monitor(connection_string=settings.applicationinsights_connection_string)
            FastAPIInstrumentor.instrument_app(app)
            logger.info("Application Insights tracing enabled", extra={"integration": "application_insights"})
        yield
    finally:
        close_model_gateway()
        close_blob_client()
        close_postgres_pool()
        from app.services.search_service import close_search_client

        close_search_client()
        close_azure_identity_clients()


app = FastAPI(
    title="AI Graduation Presentation Generator",
    version="0.2.0",
    lifespan=lifespan,
)

app.add_middleware(
    RequestRateLimitMiddleware,
    requests_per_window=settings.rate_limit_requests,
    window_seconds=settings.rate_limit_window_seconds,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:4200",
        *[origin.strip() for origin in (settings.cors_origins or "").split(",") if origin.strip()],
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router, prefix="/api")


@app.exception_handler(AzureIntegrationError)
async def azure_integration_error_handler(request: Request, exc: AzureIntegrationError):
    status_code = getattr(exc, "status_code", 502)
    logger.error(
        "Azure integration request failed",
        extra={
            "integration": exc.integration,
            "operation": "http_request",
            "status_code": status_code,
        },
    )
    body = {"detail": str(exc)}
    if isinstance(exc, ModelGatewayError):
        body.update({"code": exc.code, "retryable": exc.retryable})
    return JSONResponse(status_code=status_code, content=body)


@app.middleware("http")
async def request_logging_middleware(request: Request, call_next):
    request_id = str(uuid.uuid4())
    try:
        response = await call_next(request)
    except Exception:
        logger.exception(
            "Unhandled API request failure",
            extra={"request_id": request_id, "operation": request.method},
        )
        raise
    response.headers["X-Request-ID"] = request_id
    logger.info(
        "API request completed",
        extra={
            "request_id": request_id,
            "operation": request.method,
            "status_code": response.status_code,
        },
    )
    return response


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/health/azure")
def azure_health(principal: Principal = Depends(require_principal)):
    if settings.app_env.casefold() not in {"development", "dev", "local"}:
        administrators = {
            subject.strip()
            for subject in settings.azure_health_admin_subjects.split(",")
            if subject.strip()
        }
        if not settings.auth_required or principal.subject not in administrators:
            raise HTTPException(status_code=403, detail="This endpoint is restricted to development or authorized administrators.")

    services = check_azure_services()
    healthy = all(result["status"] == "healthy" for result in services.values())
    return JSONResponse(
        status_code=200 if healthy else 503,
        content={
            "status": "healthy" if healthy else "unhealthy",
            "services": services,
        },
    )
