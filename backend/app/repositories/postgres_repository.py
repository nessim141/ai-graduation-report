import logging
from pathlib import Path
from threading import RLock
import time
from typing import Any

import psycopg
from azure.core.exceptions import AzureError
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout

from app.core.azure_identity import get_azure_credential
from app.core.config import settings
from app.core.telemetry import integration_span
from app.services.azure_errors import AzureIntegrationError
from app.repositories.sqlite_repository import SQLiteRepository

logger = logging.getLogger(__name__)
POSTGRES_SCOPE = "https://ossrdbms-aad.database.windows.net/.default"
_pool_lock = RLock()
_postgres_pool: ConnectionPool | None = None
_postgres_pool_token_expires_at: int | None = None


def _connection_credentials(*, migration: bool = False) -> tuple[str, str, int | None]:
    if migration:
        settings.validate_postgres_migration_configuration()
        return (
            settings.azure_postgres_migration_user or "",
            settings.azure_postgres_migration_password or "",
            None,
        )
    settings.validate_postgres_auth_configuration()
    if settings.azure_auth_mode == "secrets":
        return (
            settings.azure_postgres_user or "",
            settings.azure_postgres_password or "",
            None,
        )
    token = get_azure_credential().get_token(POSTGRES_SCOPE)
    return settings.azure_postgres_user or "", token.token, getattr(token, "expires_on", None)


def _connect_kwargs(
    *,
    password: str,
    user: str,
    connect_timeout: int,
    statement_timeout_ms: int | None,
    autocommit: bool,
) -> dict[str, Any]:
    return {
        "host": settings.azure_postgres_host,
        "port": settings.azure_postgres_port,
        "dbname": settings.azure_postgres_database,
        "user": user,
        "password": password,
        "sslmode": settings.azure_postgres_sslmode,
        "row_factory": dict_row,
        "autocommit": autocommit,
        "prepare_threshold": 0,
        "connect_timeout": connect_timeout,
        "options": (
            f"-c statement_timeout={statement_timeout_ms}"
            if statement_timeout_ms is not None
            else None
        ),
    }


def open_postgres_connection(
    *,
    autocommit: bool = False,
    connect_timeout: int = 5,
    statement_timeout_ms: int | None = None,
    migration: bool = False,
) -> psycopg.Connection:
    try:
        user, password, _ = _connection_credentials(migration=migration)
        with integration_span(
            "postgresql.connect",
            "azure_database_for_postgresql",
            {"db.system": "postgresql", "db.name": settings.azure_postgres_database},
        ):
            return psycopg.connect(
                **_connect_kwargs(
                    user=user,
                    password=password,
                    connect_timeout=connect_timeout,
                    statement_timeout_ms=statement_timeout_ms,
                    autocommit=autocommit,
                )
            )
    except (AzureError, psycopg.Error, ValueError) as exc:
        logger.error(
            "Could not connect to Azure Database for PostgreSQL",
            extra={"integration": "postgresql", "error_type": type(exc).__name__},
        )
        raise AzureIntegrationError(
            "postgresql",
            "Could not connect to Azure Database for PostgreSQL.",
        ) from exc


def get_postgres_pool() -> ConnectionPool:
    global _postgres_pool, _postgres_pool_token_expires_at
    with _pool_lock:
        token_is_current = (
            _postgres_pool_token_expires_at is None
            or time.time() < _postgres_pool_token_expires_at - 120
        )
        if _postgres_pool is not None and token_is_current:
            return _postgres_pool

        old_pool = _postgres_pool
        _postgres_pool = None
        _postgres_pool_token_expires_at = None
        if old_pool is not None:
            old_pool.close()

        try:
            user, password, expires_at = _connection_credentials()
            kwargs = _connect_kwargs(
                user=user,
                password=password,
                connect_timeout=max(1, int(settings.azure_health_check_timeout_seconds)),
                statement_timeout_ms=None,
                autocommit=True,
            )
            pool = ConnectionPool(
                conninfo="",
                kwargs=kwargs,
                min_size=settings.azure_postgres_pool_min_size,
                max_size=settings.azure_postgres_pool_max_size,
                timeout=settings.azure_health_check_timeout_seconds,
                max_lifetime=1800,
                name="graduation-postgres",
                open=False,
            )
            pool.open(wait=True, timeout=settings.azure_health_check_timeout_seconds)
            _postgres_pool = pool
            _postgres_pool_token_expires_at = expires_at
            return pool
        except (AzureError, psycopg.Error, PoolTimeout, ValueError) as exc:
            logger.error(
                "Could not initialize PostgreSQL connection pool",
                extra={"integration": "postgresql", "error_type": type(exc).__name__},
            )
            raise AzureIntegrationError(
                "postgresql",
                "Could not initialize the PostgreSQL connection pool.",
            ) from exc


def close_postgres_pool() -> None:
    global _postgres_pool, _postgres_pool_token_expires_at
    with _pool_lock:
        pool = _postgres_pool
        _postgres_pool = None
        _postgres_pool_token_expires_at = None
    if pool is not None:
        pool.close()


def check_postgres_access(timeout: float) -> None:
    timeout_seconds = max(1, int(timeout))
    with open_postgres_connection(
        connect_timeout=timeout_seconds,
        statement_timeout_ms=max(1, int(timeout * 1000)),
    ) as connection:
        result = connection.execute("SELECT 1").fetchone()
        if isinstance(result, dict):
            value = next(iter(result.values()), None)
        else:
            value = result[0] if result else None
        if value != 1:
            raise AzureIntegrationError(
                "postgresql",
                "PostgreSQL connectivity query returned an unexpected result.",
            )


class _PostgresConnection:
    def __init__(self, pool: ConnectionPool):
        self.pool = pool
        self.connection: psycopg.Connection | None = None
        self._pool_context = None
        self._transaction_context = None

    def execute(self, query: str, parameters: tuple[Any, ...] = ()):
        try:
            operation = query.lstrip().split(None, 1)[0].lower()
            with integration_span(
                f"postgresql.{operation}",
                "azure_database_for_postgresql",
                {
                    "db.system": "postgresql",
                    "db.name": settings.azure_postgres_database,
                    "db.operation.name": operation,
                },
            ):
                if self.connection is None:
                    raise RuntimeError("PostgreSQL connection context has not been entered.")
                return self.connection.execute(query.replace("?", "%s"), parameters)
        except psycopg.Error as exc:
            logger.error(
                "PostgreSQL operation failed",
                extra={"integration": "postgresql", "error_type": type(exc).__name__},
            )
            raise AzureIntegrationError(
                "postgresql",
                "The PostgreSQL application data operation failed.",
            ) from exc

    def __enter__(self):
        try:
            self._pool_context = self.pool.connection(
                timeout=settings.azure_health_check_timeout_seconds,
            )
            self.connection = self._pool_context.__enter__()
            self._transaction_context = self.connection.transaction()
            self._transaction_context.__enter__()
        except (psycopg.Error, PoolTimeout) as exc:
            logger.error(
                "Could not acquire PostgreSQL connection from pool",
                extra={"integration": "postgresql", "error_type": type(exc).__name__},
            )
            raise AzureIntegrationError(
                "postgresql",
                "Could not acquire a PostgreSQL connection.",
            ) from exc
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        try:
            if self._transaction_context is not None:
                return self._transaction_context.__exit__(exc_type, exc_value, traceback)
        finally:
            if self._pool_context is not None:
                self._pool_context.__exit__(exc_type, exc_value, traceback)
        return False


class PostgresRepository(SQLiteRepository):
    def __init__(self):
        self.database_path = Path("postgres")

    def _connect(self) -> _PostgresConnection:
        return _PostgresConnection(get_postgres_pool())

    def initialize(self, connection: psycopg.Connection | None = None) -> None:
        statements = (
            """
            CREATE TABLE IF NOT EXISTS projects (
                project_id TEXT PRIMARY KEY,
                owner TEXT NOT NULL,
                title TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'created',
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS documents (
                document_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES projects(project_id),
                owner TEXT NOT NULL,
                filename TEXT NOT NULL,
                document_json TEXT NOT NULL,
                analysis_json TEXT,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS presentations (
                presentation_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES projects(project_id),
                document_id TEXT NOT NULL REFERENCES documents(document_id),
                owner TEXT NOT NULL,
                title TEXT NOT NULL,
                language TEXT NOT NULL DEFAULT 'English',
                sections_json TEXT NOT NULL,
                prioritization_approved INTEGER NOT NULL DEFAULT 0,
                plan_json TEXT,
                plan_approved INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """,
        )
        if connection is not None:
            for statement in statements:
                connection.execute(statement)
            return
        with self._connect() as pooled_connection:
            for statement in statements:
                pooled_connection.execute(statement)


def create_repository():
    if settings.database_backend == "postgres":
        return PostgresRepository()
    return SQLiteRepository(settings.resolved_database_path)
