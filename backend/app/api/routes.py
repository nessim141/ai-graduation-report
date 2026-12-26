import logging
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse

from app.core.auth import Principal, require_principal
from app.core.config import settings
from app.repositories.postgres_repository import create_repository
from app.schemas.models import (
    Presentation,
    PresentationPlan,
    PresentationPlanUpdate,
    PrioritizationUpdate,
    ProjectCreate,
    ReportSection,
    Priority,
    ContentTreatment,
)
from app.services import blob_storage, search_service
from app.services.azure_errors import AzureIntegrationError
from app.services.analysis_service import analyze_document, prioritize_sections
from app.services.document_parser import parse_document
from app.services.foundry_agent_service import FoundryAgentError
from app.graph.presentation_workflow import generate_reviewed_slides
from app.services.presentation_planner import create_plan
from app.services.pptx_generator import generate_pptx

logger = logging.getLogger(__name__)
router = APIRouter()
repository = create_repository()


@router.post("/projects")
def create_project(payload: ProjectCreate, principal: Principal = Depends(require_principal)):
    title = payload.title.strip()
    if not title:
        raise HTTPException(status_code=422, detail="Project title cannot be blank")
    return repository.create_project(principal.subject, title)


@router.get("/projects")
def list_projects(principal: Principal = Depends(require_principal)):
    return {"projects": repository.list_projects(principal.subject)}


@router.post("/documents/upload")
def upload_document(
    file: UploadFile = File(...),
    project_id: str | None = Form(default=None),
    principal: Principal = Depends(require_principal),
):
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in {".pdf", ".docx"}:
        raise HTTPException(status_code=400, detail="Only PDF and DOCX files are supported")

    project = repository.get_project(project_id, principal.subject) if project_id else None
    if project_id and project is None:
        raise HTTPException(status_code=404, detail="Project not found")

    document_id = str(uuid.uuid4())
    storage_dir = Path(settings.storage_dir)
    storage_dir.mkdir(parents=True, exist_ok=True)
    file_path = storage_dir / f"{document_id}{suffix}"

    try:
        total_bytes = 0
        with file_path.open("wb") as buffer:
            while chunk := file.file.read(1024 * 1024):
                total_bytes += len(chunk)
                if total_bytes > settings.upload_max_bytes:
                    raise HTTPException(status_code=413, detail="Uploaded file exceeds the configured size limit")
                buffer.write(chunk)
        if total_bytes == 0:
            raise HTTPException(status_code=400, detail="Uploaded file is empty")
        document = parse_document(document_id, file_path)
    except HTTPException:
        file_path.unlink(missing_ok=True)
        raise
    except Exception as exc:
        file_path.unlink(missing_ok=True)
        logger.exception("Uploaded document parsing failed")
        raise HTTPException(status_code=422, detail="The uploaded document could not be processed") from exc

    if project is None:
        project = repository.create_project(
            principal.subject,
            Path(file.filename or "Graduation project").stem[:200],
        )

    extracted_assets = document.pop("assets", [])
    document["figures"] = [
        {key: value for key, value in asset.items() if key != "data"}
        for asset in extracted_assets
    ]
    blob_name = f"{project['project_id']}/{document_id}/{document_id}{suffix}"
    blob_uploaded = False
    uploaded_asset_blobs = []
    try:
        if blob_storage.is_configured():
            blob_storage.upload_file(settings.azure_storage_container_reports, blob_name, file_path)
            blob_uploaded = True
            document["storage_ref"] = {
                "container": settings.azure_storage_container_reports,
                "blob_name": blob_name,
            }
        asset_references = []
        for asset in extracted_assets:
            asset_name = f"{asset['asset_id']}-{Path(asset['filename']).name}"
            asset_blob_name = f"{project['project_id']}/{document_id}/{asset_name}"
            if blob_storage.is_configured():
                blob_storage.upload_bytes(
                    settings.azure_storage_container_assets,
                    asset_blob_name,
                    asset["data"],
                    asset["content_type"],
                )
                uploaded_asset_blobs.append(asset_blob_name)
                asset_references.append({
                    **{key: value for key, value in asset.items() if key != "data"},
                    "container": settings.azure_storage_container_assets,
                    "blob_name": asset_blob_name,
                })
            else:
                asset_path = (
                    Path(settings.storage_dir)
                    / "extracted-assets"
                    / project["project_id"]
                    / document_id
                    / asset_name
                )
                asset_path.parent.mkdir(parents=True, exist_ok=True)
                asset_path.write_bytes(asset["data"])
                asset_references.append({
                    **{key: value for key, value in asset.items() if key != "data"},
                    "local_path": str(asset_path),
                })
        document["assets"] = asset_references
        if search_service.is_configured():
            indexed_chunks = search_service.index_document(
                project["project_id"],
                document_id,
                file.filename or file_path.name,
                document.get("sections", []),
            )
            document["indexed_chunk_count"] = indexed_chunks
        repository.create_document(
            document_id,
            project["project_id"],
            principal.subject,
            file.filename or file_path.name,
            document,
        )
    except AzureIntegrationError:
        if search_service.is_configured():
            try:
                search_service.delete_document(project["project_id"], document_id)
            except AzureIntegrationError:
                logger.exception("Unable to clean up report index after upload failure")
        if blob_uploaded:
            try:
                blob_storage.delete_blob(settings.azure_storage_container_reports, blob_name)
            except AzureIntegrationError:
                logger.exception("Unable to clean up uploaded report after integration failure")
        for asset_blob_name in uploaded_asset_blobs:
            try:
                blob_storage.delete_blob(settings.azure_storage_container_assets, asset_blob_name)
            except AzureIntegrationError:
                logger.exception("Unable to clean up extracted asset after integration failure")
        raise
    finally:
        if blob_storage.is_configured():
            file_path.unlink(missing_ok=True)

    return {
        "document_id": document_id,
        "project_id": project["project_id"],
        "filename": file.filename,
        "page_count": document["page_count"],
        "status": "uploaded",
    }


@router.get("/documents/{document_id}")
def get_document(document_id: str, principal: Principal = Depends(require_principal)):
    record = repository.get_document(document_id, principal.subject)
    if not record:
        raise HTTPException(status_code=404, detail="Document not found")
    document = record["document"]
    return {
        "document_id": document_id,
        "project_id": record["project_id"],
        "filename": record["filename"],
        "title": document["title"],
        "page_count": document["page_count"],
        "status": "analyzed" if record["analysis"] else "uploaded",
    }


@router.post("/analysis/{document_id}")
def start_analysis(document_id: str, principal: Principal = Depends(require_principal)):
    record = repository.get_document(document_id, principal.subject)
    if not record:
        raise HTTPException(status_code=404, detail="Document not found")
    logger.info(
        "Document analysis request started",
        extra={
            "integration": "foundry",
            "operation": "document_analysis",
            "node": "document_analysis",
            "stage": "api_input",
        },
    )
    try:
        analysis = analyze_document(record["document"])
    except FoundryAgentError as exc:
        logger.error(
            "Document analysis request failed",
            extra={
                "integration": exc.integration,
                "operation": "document_analysis",
                "node": "document_analysis",
                "stage": "api_error_translation",
                "exception_type": type(exc).__name__,
                "exception_message": str(exc),
            },
        )
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    logger.info(
        "Document analysis stage completed",
        extra={
            "integration": "foundry",
            "operation": "document_analysis",
            "node": "document_analysis",
            "stage": "analysis_result",
            "section_count": analysis["section_count"],
        },
    )
    if not repository.save_analysis(document_id, principal.subject, analysis):
        logger.error(
            "Document analysis persistence did not update a document",
            extra={
                "integration": settings.database_backend,
                "operation": "document_analysis",
                "node": "document_analysis",
                "stage": "repository_persistence",
                "exception_type": "AnalysisPersistenceError",
                "exception_message": "No document row was updated.",
            },
        )
        raise HTTPException(status_code=500, detail="The analysis could not be saved.")
    logger.info(
        "Document analysis persisted",
        extra={
            "integration": settings.database_backend,
            "operation": "document_analysis",
            "node": "document_analysis",
            "stage": "repository_persistence",
            "section_count": analysis["section_count"],
        },
    )
    return analysis


@router.get("/analysis/{document_id}")
def get_analysis(document_id: str, principal: Principal = Depends(require_principal)):
    record = repository.get_document(document_id, principal.subject)
    if not record:
        raise HTTPException(status_code=404, detail="Document not found")
    if not record["analysis"]:
        raise HTTPException(status_code=409, detail="Document analysis has not been started")
    return record["analysis"]


@router.get("/documents/{document_id}/sections")
def get_document_sections(document_id: str, principal: Principal = Depends(require_principal)):
    record = repository.get_document(document_id, principal.subject)
    if not record:
        raise HTTPException(status_code=404, detail="Document not found")
    if not record["analysis"]:
        raise HTTPException(status_code=409, detail="Analyze the document before requesting its sections")
    return {"document_id": document_id, "sections": record["analysis"]["sections"]}


@router.post("/presentations")
def create_presentation(
    document_id: str,
    title: str | None = None,
    language: str = "English",
    principal: Principal = Depends(require_principal),
):
    record = repository.get_document(document_id, principal.subject)
    if not record:
        raise HTTPException(status_code=404, detail="Document not found")
    if not record["analysis"]:
        raise HTTPException(status_code=409, detail="Analyze the document before creating a presentation")

    presentation_id = str(uuid.uuid4())
    repository.create_presentation(
        presentation_id,
        record["project_id"],
        document_id,
        principal.subject,
        (title or record["document"]["title"]).strip(),
        language,
        [],
    )
    return repository.get_presentation(presentation_id, principal.subject)


@router.post("/presentations/{presentation_id}/prioritize")
def start_prioritization(presentation_id: str, principal: Principal = Depends(require_principal)):
    presentation = _get_owned_presentation(presentation_id, principal.subject)
    document = repository.get_document(presentation["document_id"], principal.subject)
    if not document or not document["analysis"]:
        raise HTTPException(status_code=409, detail="Analyze the source document first")

    recommendations = document["analysis"]["sections"]
    previous = {section["section_id"]: section for section in presentation["sections"]}
    merged = []
    for recommendation in recommendations:
        section = ReportSection.model_validate(recommendation)
        prior = previous.get(section.section_id)
        if prior and prior.get("user_override"):
            section = ReportSection.model_validate({
                **section.model_dump(mode="json"),
                "priority": Priority(prior["priority"]),
                "treatment": ContentTreatment(prior["treatment"]),
                "mandatory": prior["mandatory"],
                "user_override": True,
                "user_instructions": prior.get("user_instructions"),
            })
        merged.append(section.model_dump(mode="json"))

    merged = prioritize_sections(merged)
    repository.save_presentation_sections(presentation_id, principal.subject, merged)
    return {"presentation_id": presentation_id, "sections": merged, "approval_required": True}


@router.patch("/presentations/{presentation_id}/prioritization")
def update_prioritization(
    presentation_id: str,
    payload: PrioritizationUpdate,
    principal: Principal = Depends(require_principal),
):
    presentation = _get_owned_presentation(presentation_id, principal.subject)
    sections = presentation["sections"]
    by_id = {section["section_id"]: section for section in sections}
    for update in payload.sections:
        section = by_id.get(update.section_id)
        if section is None:
            raise HTTPException(status_code=422, detail=f"Unknown section_id: {update.section_id}")
        values = update.model_dump(exclude_unset=True, exclude={"section_id"}, mode="json")
        for field, value in values.items():
            section[field] = value
        if values:
            section["user_override"] = True

    repository.save_presentation_sections(presentation_id, principal.subject, sections)
    return {"presentation_id": presentation_id, "sections": sections, "approval_required": True}


@router.post("/presentations/{presentation_id}/approve-prioritization")
def approve_prioritization(presentation_id: str, principal: Principal = Depends(require_principal)):
    presentation = _get_owned_presentation(presentation_id, principal.subject)
    if not presentation["sections"]:
        raise HTTPException(status_code=409, detail="Run prioritization before approving it")
    repository.save_presentation_sections(
        presentation_id,
        principal.subject,
        presentation["sections"],
        approved=True,
    )
    plan = create_plan(presentation["title"], presentation["sections"])
    repository.save_presentation_plan(presentation_id, principal.subject, plan.model_dump(mode="json"))
    return {
        "presentation_id": presentation_id,
        "prioritization_approved": True,
        "plan_approved": False,
        "plan": plan.model_dump(mode="json"),
    }


@router.get("/presentations/{presentation_id}")
def get_presentation(presentation_id: str, principal: Principal = Depends(require_principal)):
    return _get_owned_presentation(presentation_id, principal.subject)


@router.get("/presentations/{presentation_id}/plan")
def get_presentation_plan(presentation_id: str, principal: Principal = Depends(require_principal)):
    presentation = _get_owned_presentation(presentation_id, principal.subject)
    if not presentation["plan"]:
        raise HTTPException(status_code=409, detail="Approve prioritization to create a slide plan")
    return presentation["plan"]


@router.patch("/presentations/{presentation_id}/plan")
def update_presentation_plan(
    presentation_id: str,
    payload: PresentationPlanUpdate,
    principal: Principal = Depends(require_principal),
):
    presentation = _get_owned_presentation(presentation_id, principal.subject)
    if not presentation["plan"]:
        raise HTTPException(status_code=409, detail="Create a slide plan before editing it")
    valid_sections = {section["section_id"] for section in presentation["sections"]}
    for slide in payload.plan.slides:
        unknown = set(slide.source_section_ids) - valid_sections
        if unknown:
            raise HTTPException(status_code=422, detail=f"Unknown source section IDs: {', '.join(sorted(unknown))}")
    repository.save_presentation_plan(presentation_id, principal.subject, payload.plan.model_dump(mode="json"))
    return {"presentation_id": presentation_id, **payload.plan.model_dump(mode="json"), "approved": False}


@router.post("/presentations/{presentation_id}/approve-plan")
def approve_presentation_plan(presentation_id: str, principal: Principal = Depends(require_principal)):
    presentation = _get_owned_presentation(presentation_id, principal.subject)
    if not presentation["prioritization_approved"]:
        raise HTTPException(status_code=409, detail="Approve prioritization before approving the plan")
    if not presentation["plan"]:
        raise HTTPException(status_code=409, detail="Create a slide plan before approving it")
    plan = PresentationPlan.model_validate(presentation["plan"])
    repository.save_presentation_plan(
        presentation_id,
        principal.subject,
        plan.model_dump(mode="json"),
        approved=True,
    )
    return {"presentation_id": presentation_id, "approved": True, **plan.model_dump(mode="json")}


@router.post("/presentations/{presentation_id}/generate")
@router.post("/presentations/{presentation_id}/export")
def generate_presentation(presentation_id: str, principal: Principal = Depends(require_principal)):
    presentation = _get_owned_presentation(presentation_id, principal.subject)
    if not presentation["plan_approved"] or not presentation["plan"]:
        raise HTTPException(status_code=409, detail="Approve the one-slide plan before exporting")

    source_record = repository.get_document(presentation["document_id"], principal.subject)
    if not source_record or not source_record["analysis"]:
        raise HTTPException(status_code=409, detail="Analyze the source report before exporting")
    plan = PresentationPlan.model_validate(presentation["plan"])
    generated_slides, evaluation = generate_reviewed_slides(
        project_id=presentation["project_id"],
        document_id=presentation["document_id"],
        presentation_id=presentation_id,
        title=presentation["title"],
        analysis=source_record["analysis"],
        document=source_record["document"],
        plan=plan.model_dump(mode="json"),
    )
    content = Presentation(
        presentation_id=presentation_id,
        title=presentation["title"],
        language=presentation["language"],
        owner=principal.subject,
        slides=generated_slides,
    )
    output_path = Path(settings.storage_dir) / f"{presentation_id}.pptx"
    generate_pptx(content, output_path)
    if blob_storage.is_configured():
        try:
            blob_storage.upload_file(
                settings.azure_storage_container_outputs,
                f"{presentation['project_id']}/{presentation_id}.pptx",
                output_path,
            )
        finally:
            output_path.unlink(missing_ok=True)
    logger.info(
        "Presentation export completed",
        extra={
            "operation": "presentation_export",
            "integration": "langgraph",
            "evaluation_status": evaluation["overall_status"],
        },
    )
    return {
        "status": "completed",
        "download_url": f"/api/presentations/{presentation_id}/download",
        "quality": evaluation,
    }


@router.get("/presentations/{presentation_id}/slides")
def get_presentation_slides(presentation_id: str, principal: Principal = Depends(require_principal)):
    presentation = _get_owned_presentation(presentation_id, principal.subject)
    if not presentation["plan"]:
        raise HTTPException(status_code=409, detail="Create a slide plan first")
    return {"presentation_id": presentation_id, "slides": presentation["plan"]["slides"]}


@router.get("/presentations/{presentation_id}/download")
def download_presentation(presentation_id: str, principal: Principal = Depends(require_principal)):
    presentation = _get_owned_presentation(presentation_id, principal.subject)
    if blob_storage.is_configured():
        data = blob_storage.download_bytes(
            settings.azure_storage_container_outputs,
            f"{presentation['project_id']}/{presentation_id}.pptx",
        )
        return StreamingResponse(
            iter([data]),
            media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
            headers={"Content-Disposition": 'attachment; filename="graduation-presentation.pptx"'},
        )
    output_path = Path(settings.storage_dir) / f"{presentation_id}.pptx"
    if not output_path.exists():
        raise HTTPException(status_code=404, detail="Presentation has not been exported")
    return FileResponse(
        output_path,
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        filename="graduation-presentation.pptx",
    )


def _get_owned_presentation(presentation_id: str, owner: str) -> dict[str, Any]:
    presentation = repository.get_presentation(presentation_id, owner)
    if not presentation:
        raise HTTPException(status_code=404, detail="Presentation not found")
    return presentation
