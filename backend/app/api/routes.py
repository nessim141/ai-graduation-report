import shutil
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from app.core.config import settings
from app.schemas.models import Presentation
from app.services.document_parser import parse_document
from app.services.pptx_generator import generate_pptx
from app.services.slide_generator import create_outline
from app.core.auth import Principal, require_principal

router = APIRouter()
documents: dict[str, dict] = {}
presentations: dict[str, Presentation] = {}


@router.post("/documents/upload")
async def upload_document(file: UploadFile = File(...), principal: Principal = Depends(require_principal)):
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in {".pdf", ".docx"}:
        raise HTTPException(status_code=400, detail="Only PDF and DOCX files are supported")

    document_id = str(uuid.uuid4())
    storage_dir = Path(settings.storage_dir)
    storage_dir.mkdir(parents=True, exist_ok=True)
    file_path = storage_dir / f"{document_id}{suffix}"

    with file_path.open("wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    try:
        document = parse_document(document_id, file_path)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    document["_owner"] = principal.subject
    documents[document_id] = document
    return {"document_id": document_id, "filename": file.filename, "page_count": document["page_count"]}


@router.get("/documents/{document_id}")
def get_document(document_id: str, principal: Principal = Depends(require_principal)):
    document = documents.get(document_id)
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")
    if document.get("_owner") != principal.subject:
        raise HTTPException(status_code=404, detail="Document not found")
    return {key: value for key, value in document.items() if key != "_owner"}


@router.post("/presentations")
def create_presentation(document_id: str, title: str | None = None, language: str = "English", principal: Principal = Depends(require_principal)):
    document = documents.get(document_id)
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")
    if document.get("_owner") != principal.subject:
        raise HTTPException(status_code=404, detail="Document not found")

    presentation = create_outline(document, title or document["title"], language)
    presentation.owner = principal.subject
    presentations[presentation.presentation_id] = presentation
    return presentation


@router.get("/presentations/{presentation_id}")
def get_presentation(presentation_id: str, principal: Principal = Depends(require_principal)):
    presentation = presentations.get(presentation_id)
    if not presentation:
        raise HTTPException(status_code=404, detail="Presentation not found")
    if presentation.owner != principal.subject:
        raise HTTPException(status_code=404, detail="Presentation not found")
    return presentation


@router.post("/presentations/{presentation_id}/generate")
def generate_presentation(presentation_id: str, principal: Principal = Depends(require_principal)):
    presentation = presentations.get(presentation_id)
    if not presentation:
        raise HTTPException(status_code=404, detail="Presentation not found")
    if presentation.owner != principal.subject:
        raise HTTPException(status_code=404, detail="Presentation not found")

    output_path = Path(settings.storage_dir) / f"{presentation_id}.pptx"
    generate_pptx(presentation, output_path)
    return {"status": "completed", "download_url": f"/api/presentations/{presentation_id}/download"}


@router.get("/presentations/{presentation_id}/download")
def download_presentation(presentation_id: str, principal: Principal = Depends(require_principal)):
    presentation = presentations.get(presentation_id)
    if not presentation or presentation.owner != principal.subject:
        raise HTTPException(status_code=404, detail="Presentation not found")
    output_path = Path(settings.storage_dir) / f"{presentation_id}.pptx"
    if not output_path.exists():
        raise HTTPException(status_code=404, detail="Presentation has not been generated")
    return FileResponse(output_path, media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation", filename="graduation-presentation.pptx")
