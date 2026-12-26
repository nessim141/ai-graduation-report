import logging
from functools import lru_cache
import time
from typing import Any

from azure.core.exceptions import AzureError
from azure.search.documents import SearchClient
from azure.search.documents.indexes import SearchIndexClient
from azure.search.documents.models import VectorizedQuery

from app.core.azure_identity import get_azure_credential
from app.core.config import settings
from app.core.telemetry import integration_span
from app.services.azure_errors import AzureIntegrationError
from app.services.model_gateway import get_model_gateway

logger = logging.getLogger(__name__)
CHUNK_CHARACTERS = 2400


def is_configured() -> bool:
    return settings.search_backend == "azure_ai_search"


@lru_cache(maxsize=1)
def _get_search_client() -> SearchClient:
    if not settings.azure_search_endpoint:
        raise AzureIntegrationError("azure_ai_search", "Azure AI Search is not configured.")
    if settings.azure_search_auth_mode != "entra":
        raise AzureIntegrationError("azure_ai_search", "Azure AI Search must use Microsoft Entra ID.")
    try:
        return SearchClient(
            endpoint=settings.azure_search_endpoint,
            index_name=settings.azure_search_index_name,
            credential=get_azure_credential(),
            connection_timeout=settings.azure_search_connection_timeout_seconds,
            read_timeout=settings.azure_search_read_timeout_seconds,
        )
    except (AzureError, ValueError) as exc:
        logger.error(
            "Could not initialize Azure AI Search client",
            extra={"integration": "azure_ai_search", "error_type": type(exc).__name__},
        )
        raise AzureIntegrationError("azure_ai_search", "Could not initialize Azure AI Search.") from exc


def index_document(
    project_id: str,
    document_id: str,
    filename: str,
    sections: list[dict[str, Any]],
) -> int:
    chunks = []
    for section in sections:
        content = str(section.get("content") or "").strip()
        if not content:
            continue
        section_id = str(
            section.get("section_id")
            or f"page-{section.get('page_start', section.get('page', len(chunks) + 1))}"
        )
        for index, start in enumerate(range(0, len(content), CHUNK_CHARACTERS)):
            chunk_text = content[start:start + CHUNK_CHARACTERS]
            chunks.append({
                "id": f"{document_id}-{section_id}-{index}",
                "project_id": project_id,
                "document_id": document_id,
                "content": chunk_text,
                "page_number": section.get("page_start", section.get("page")),
                "page_end": section.get("page_end", section.get("page")),
                "chapter": section.get("parent_id") or "",
                "section": section.get("title") or section.get("heading") or "",
                "section_id": section_id,
                "chunk_index": index,
                "source_filename": filename,
            })
    if not chunks:
        logger.info("No non-empty report chunks to index", extra={"integration": "azure_ai_search"})
        return 0

    vectors = get_model_gateway().create_embeddings([chunk["content"] for chunk in chunks])
    for chunk, vector in zip(chunks, vectors):
        chunk["content_vector"] = vector
    try:
        with integration_span(
            "azure_ai_search.index_documents",
            "azure_ai_search",
            {"search.document_count": len(chunks), "search.index": settings.azure_search_index_name},
        ):
            results = _get_search_client().upload_documents(documents=chunks)
    except AzureError as exc:
        logger.error(
            "Azure AI Search indexing failed",
            extra={"integration": "azure_ai_search", "operation": "index", "error_type": type(exc).__name__},
        )
        raise AzureIntegrationError("azure_ai_search", "Could not index report content in Azure AI Search.") from exc

    failed = [result for result in results if not result.succeeded]
    if failed:
        logger.error(
            "Azure AI Search rejected report chunks",
            extra={"integration": "azure_ai_search", "operation": "index", "failed_count": len(failed)},
        )
        raise AzureIntegrationError("azure_ai_search", "Azure AI Search rejected one or more report chunks.")
    return len(chunks)


def retrieve_evidence(
    query: str,
    project_id: str,
    document_id: str,
    top_k: int | None = None,
) -> list[dict[str, Any]]:
    return retrieve_many([query], project_id, document_id, top_k)[0]


def retrieve_many(
    queries: list[str],
    project_id: str,
    document_id: str,
    top_k: int | None = None,
) -> list[list[dict[str, Any]]]:
    nonempty = [(index, query) for index, query in enumerate(queries) if query.strip()]
    output: list[list[dict[str, Any]]] = [[] for _ in queries]
    if not nonempty:
        return output
    limit = top_k or settings.azure_search_top_k
    vectors = get_model_gateway().create_embeddings([query for _, query in nonempty])
    escaped_project = project_id.replace("'", "''")
    escaped_document = document_id.replace("'", "''")
    filter_expression = (
        f"project_id eq '{escaped_project}' and document_id eq '{escaped_document}'"
    )
    query_index = None
    query_started_at = None
    try:
        client = _get_search_client()
        for query_index, ((index, query), vector) in enumerate(zip(nonempty, vectors), start=1):
            query_started_at = time.monotonic()
            with integration_span(
                "azure_ai_search.hybrid_query",
                "azure_ai_search",
                {
                    "search.index": settings.azure_search_index_name,
                    "search.top_k": limit,
                    "search.query_index": query_index,
                    "search.timeout_seconds": settings.azure_search_read_timeout_seconds,
                    "search.project_id": project_id,
                    "search.document_id": document_id,
                },
            ):
                results = client.search(
                    search_text=query,
                    vector_queries=[
                        VectorizedQuery(
                            vector=vector,
                            k_nearest_neighbors=limit,
                            fields="content_vector",
                        )
                    ],
                    filter=filter_expression,
                    top=limit,
                    timeout=settings.azure_search_read_timeout_seconds,
                    select=[
                        "id",
                        "project_id",
                        "document_id",
                        "content",
                        "page_number",
                        "page_end",
                        "section",
                        "section_id",
                        "source_filename",
                    ],
                )
                output[index] = [
                    {
                        "chunk_id": result["id"],
                        "project_id": result["project_id"],
                        "document_id": result["document_id"],
                        "content": result["content"],
                        "page_number": result.get("page_number"),
                        "page_end": result.get("page_end"),
                        "section": result.get("section"),
                        "section_id": result.get("section_id"),
                        "source_filename": result.get("source_filename"),
                        "score": result.get("@search.score"),
                    }
                    for result in results
                ]
            logger.info(
                "Azure AI Search query completed",
                extra={
                    "integration": "azure_ai_search",
                    "operation": "search",
                    "node": "research_agent",
                    "stage": "vector_search_retrieval",
                    "query_index": query_index,
                    "duration_ms": int((time.monotonic() - query_started_at) * 1000),
                    "result_count": len(output[index]),
                },
            )
        return output
    except AzureError as exc:
        elapsed_ms = (
            int((time.monotonic() - query_started_at) * 1000)
            if query_started_at is not None
            else 0
        )
        logger.exception(
            "Azure AI Search retrieval failed",
            extra={
                "integration": "azure_ai_search",
                "operation": "search",
                "node": "research_agent",
                "stage": "vector_search_retrieval",
                "exception_type": type(exc).__name__,
                "exception_message": str(exc),
                "query_index": query_index,
                "duration_ms": elapsed_ms,
                "timeout_seconds": settings.azure_search_read_timeout_seconds,
            },
        )
        raise AzureIntegrationError("azure_ai_search", "Could not retrieve report evidence from Azure AI Search.") from exc


def delete_document(project_id: str, document_id: str) -> None:
    escaped_project = project_id.replace("'", "''")
    escaped_document = document_id.replace("'", "''")
    try:
        client = _get_search_client()
        existing = client.search(
            search_text="*",
            filter=(
                f"project_id eq '{escaped_project}' and document_id eq '{escaped_document}'"
            ),
            select=["id"],
            top=1000,
        )
        ids = [{"id": result["id"]} for result in existing]
        results = client.delete_documents(documents=ids) if ids else []
        if any(not result.succeeded for result in results):
            raise AzureIntegrationError("azure_ai_search", "Azure AI Search could not delete all document chunks.")
    except AzureError as exc:
        logger.error(
            "Azure AI Search document cleanup failed",
            extra={"integration": "azure_ai_search", "operation": "delete", "error_type": type(exc).__name__},
        )
        raise AzureIntegrationError("azure_ai_search", "Could not remove the report from Azure AI Search.") from exc


def close_search_client() -> None:
    if _get_search_client.cache_info().currsize:
        _get_search_client().close()
    _get_search_client.cache_clear()


def check_index_access(timeout: float) -> None:
    if not is_configured():
        raise AzureIntegrationError("azure_ai_search", "Azure AI Search is not selected.")
    results = _get_search_client().search(
        search_text="*",
        top=1,
        select=["id"],
        timeout=timeout,
    )
    next(iter(results), None)


def inspect_index_schema(timeout: float | None = None) -> dict[str, Any]:
    """Read the existing index definition without creating or changing it."""
    if not settings.azure_search_endpoint:
        raise AzureIntegrationError("azure_ai_search", "Azure AI Search is not configured.")
    try:
        client = SearchIndexClient(
            endpoint=settings.azure_search_endpoint,
            credential=get_azure_credential(),
        )
        try:
            with integration_span(
                "azure_ai_search.inspect_index_schema",
                "azure_ai_search",
                {"search.index": settings.azure_search_index_name},
            ):
                index = client.get_index(
                    settings.azure_search_index_name,
                    timeout=timeout or settings.azure_health_check_timeout_seconds,
                )
        finally:
            client.close()
    except AzureError as exc:
        logger.error(
            "Azure AI Search index schema inspection failed",
            extra={"integration": "azure_ai_search", "error_type": type(exc).__name__},
        )
        raise AzureIntegrationError(
            "azure_ai_search",
            "Could not read the configured Azure AI Search index schema.",
        ) from exc

    fields = {field.name: field for field in index.fields}
    required_fields = {
        "id",
        "project_id",
        "document_id",
        "content",
        "content_vector",
        "page_number",
        "page_end",
        "chapter",
        "section",
        "section_id",
        "chunk_index",
        "source_filename",
    }
    missing = sorted(required_fields.difference(fields))
    issues = [f"Missing required field: {name}" for name in missing]
    key_fields = [field.name for field in index.fields if getattr(field, "key", False)]
    if key_fields != ["id"]:
        issues.append("The index key field must be id.")
    for name in ("project_id", "document_id"):
        if name in fields and not getattr(fields[name], "filterable", False):
            issues.append(f"The {name} field must be filterable.")
    if "content" in fields and not getattr(fields["content"], "searchable", False):
        issues.append("The content field must be searchable.")
    if (
        "content_vector" in fields
        and getattr(fields["content_vector"], "vector_search_dimensions", None)
        != settings.azure_foundry_embedding_dimensions
    ):
        issues.append(
            "The content_vector field dimensions must match the configured embedding dimensions."
        )
    return {"valid": not issues, "issues": issues}
