# Azure AI Search RAG Design

## Purpose and boundaries

Azure AI Search is the evidence retrieval layer for report-grounded presentation generation. It stores searchable chunks and vectors, not authoritative project records or workflow state. The relational repository remains authoritative for owners, projects, document metadata, approvals, section overrides, presentations and jobs.

The Research and Retrieval Agent (Agent 2) retrieves evidence for topics selected by the Presentation Architect. It does not decide which report sections are important, generate slides, or make unsupported claims.

## Ingestion pipeline

1. FastAPI validates the upload, associates it with an owned project, and stores the original privately.
2. The extraction service reads PDF/DOCX text and preserves page numbers, headings, hierarchy and source filename.
3. The normalization service removes extraction artifacts while retaining original page/section references.
4. The chunking service creates section-aware passages. It should avoid crossing major section boundaries; large sections may yield multiple ordered chunks.
5. The embedding adapter generates vectors using a compatible embedding deployment. Chat and embedding models are separate capabilities.
6. The indexing service writes documents in batches to Azure AI Search, using stable chunk IDs so retries can update rather than duplicate chunks.
7. The job is marked indexed only after all chunks have been accepted; partial failures are explicit and retryable.

The first milestone uses PDF/DOCX text extraction. OCR for scanned PDFs is optional and should be added behind a dedicated extraction adapter.

## Index contract

Recommended initial index name: `graduation-report-index`.

| Field | Type | Search/configuration purpose |
|---|---|---|
| `id` | String, key | Stable unique chunk ID |
| `project_id` | String, filterable | Server-enforced project isolation |
| `document_id` | String, filterable | Server-enforced source document scope |
| `owner_id` | String, filterable | Optional additional tenant/owner filter |
| `content` | String, searchable | Extracted passage text |
| `content_vector` | Collection of float | Embedding vector with configured dimensions/profile |
| `page_number` | Integer, filterable/sortable | Original page citation |
| `page_end` | Integer, filterable/sortable | End page for multi-page passages |
| `chapter` | String, searchable/filterable | Top-level section |
| `section` | String, searchable/filterable | Specific heading/subsection |
| `section_id` | String, filterable | Link to extracted report section |
| `chunk_index` | Integer, filterable/sortable | Stable order within the section/document |
| `source_filename` | String, searchable | Display and provenance |

Configure vector dimensions and the vector profile to match the selected embedding deployment; do not hard-code a model assumption into chunking or the API contract.

## Retrieval contract

The backend supplies query text, `project_id`, `document_id`, result limit and optional section constraints. The service must construct the filter from authenticated, persisted ownership context; it must not accept an untrusted client filter as authorization.

Use hybrid retrieval to combine keyword matching and vector similarity. Semantic reranking can be enabled when supported by the selected Azure AI Search tier and configuration. Return normalized evidence records:

```json
{
  "chunk_id": "stable-chunk-id",
  "document_id": "document-id",
  "section_id": "section-id",
  "content": "Evidence passage from the source report.",
  "page_number": 12,
  "page_end": 13,
  "section": "System Architecture",
  "score": 0.82
}
```

The response should include a retrieval sufficiency signal based on configurable deterministic criteria, but the signal is advisory. If evidence is insufficient, the workflow should ask for another query, flag the slide for review, or report a gap; it must not fabricate a citation.

## Isolation, citations and lifecycle

- Every query is filtered to the exact authorized project and source document. Include owner/tenant filters when needed by the identity model.
- Test cross-document and cross-project isolation as a security invariant, including direct service calls and malformed IDs.
- Persist chunk IDs and page/section metadata through Agent 2, slide generation, quality evaluation and final slide sources.
- Delete or re-index all document chunks when a source document is replaced or deleted, according to the product's retention policy.
- Keep a stable mapping from Search chunk to extracted section and source page, and validate every generated citation against retrieved evidence.
- Restrict Search access through Entra identity/managed identity and least-privilege roles; do not put Search admin keys or Azure credentials in Angular.

## Configuration and cost considerations

Required deployment settings include Search endpoint/index, embedding deployment, vector dimensions/profile and model endpoint/deployment names. Development authenticates to Search with Azure CLI credentials; production uses the configured user-assigned managed identity without developer-credential fallback. Do not assume that Azure AI Search is free or that a given tier supports vector/semantic features; verify regional availability, tier limits and current pricing before provisioning.

## Implementation acceptance criteria

- PDF and DOCX ingestion retains page and section provenance.
- Re-running a failed indexing job does not create duplicate chunks.
- Hybrid queries return relevant evidence with chunk, page and section metadata.
- A query for one document cannot return another document's content.
- Missing Search configuration and Azure failures are explicit, observable failures; there is no silent rule-based substitute.
- Generated technical claims retain citations that resolve to retrieved chunks and extracted source pages.
