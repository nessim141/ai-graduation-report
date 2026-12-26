from io import BytesIO
from inspect import iscoroutinefunction
import pytest
import fitz
from docx import Document
from docx.shared import Inches
from fastapi.testclient import TestClient
from PIL import Image
from pptx import Presentation as PptxFile

from app.core.auth import Principal, require_principal
from app.main import app
from app.repositories.sqlite_repository import SQLiteRepository
from app.schemas.models import PresentationPlan
from app.services.analysis_service import analyze_document
from app.services.document_parser import parse_document
from app.api import routes


@pytest.fixture
def client(tmp_path, monkeypatch):
    original_repository = routes.repository
    routes.repository = SQLiteRepository(tmp_path / "test.sqlite3")
    monkeypatch.setattr(routes.settings, "app_env", "development")
    monkeypatch.setattr(routes.settings, "storage_dir", str(tmp_path / "storage"))
    monkeypatch.setattr(routes.settings, "ai_analysis_provider", "rule_based")
    monkeypatch.setattr(routes.settings, "database_backend", "sqlite")
    monkeypatch.setattr(routes.settings, "search_backend", "local")
    monkeypatch.setattr(routes.settings, "storage_backend", "local")
    app.dependency_overrides[require_principal] = lambda: Principal("test-user")
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    routes.repository = original_repository


def report_file() -> bytes:
    document = Document()
    document.add_heading("Smart Irrigation System", level=1)
    document.add_paragraph("This project builds a water-efficient irrigation platform.")
    document.add_heading("1 System Architecture", level=1)
    document.add_paragraph("The architecture contains a sensor network and cloud application.")
    document.add_heading("1.1 Data Pipeline", level=2)
    document.add_paragraph("The data pipeline processes sensor measurements and stores results.")
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def report_with_image_file() -> bytes:
    image_buffer = BytesIO()
    Image.new("RGB", (4, 4), (30, 60, 90)).save(image_buffer, format="PNG")
    image_buffer.seek(0)
    document = Document()
    document.add_heading("Image Report", level=1)
    document.add_picture(image_buffer, width=Inches(0.5))
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_upload_endpoint_runs_blocking_integrations_outside_event_loop():
    assert not iscoroutinefunction(routes.upload_document)


def test_plan_requires_exactly_one_slide_and_twenty_minutes():
    slide = {
        "slide_number": 1,
        "title": "Title",
        "objective": "Introduce the project",
        "visual_type": "title",
        "duration_seconds": 1200,
    }
    with pytest.raises(ValueError, match="exactly 1 slide"):
        PresentationPlan(total_slides=2, slides=[slide])
    with pytest.raises(ValueError, match="1200 seconds"):
        PresentationPlan(slides=[{**slide, "duration_seconds": 1199}])


def test_first_prototype_flow_persists_overrides_and_exports_one_slide(client, tmp_path, monkeypatch):
    project = client.post("/api/projects", json={"title": "Irrigation Defense"}).json()
    assert client.get("/api/projects").json()["projects"][0]["project_id"] == project["project_id"]
    upload = client.post(
        "/api/documents/upload",
        data={"project_id": project["project_id"]},
        files={"file": ("report.docx", report_file(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert upload.status_code == 200
    document_id = upload.json()["document_id"]

    analysis = client.post(f"/api/analysis/{document_id}")
    assert analysis.status_code == 200
    assert analysis.json()["analysis_method"] == "rule_based_initial"
    assert any(section["section_number"] == "1.1" for section in analysis.json()["sections"])

    draft = client.post(f"/api/presentations?document_id={document_id}").json()
    prioritized = client.post(f"/api/presentations/{draft['presentation_id']}/prioritize").json()
    section = prioritized["sections"][0]
    changed = client.patch(
        f"/api/presentations/{draft['presentation_id']}/prioritization",
        json={"sections": [{"section_id": section["section_id"], "priority": "critical", "mandatory": True}]},
    )
    assert changed.status_code == 200

    routes.repository = SQLiteRepository(tmp_path / "test.sqlite3")
    approved_priorities = client.post(f"/api/presentations/{draft['presentation_id']}/approve-prioritization")
    assert approved_priorities.status_code == 200
    plan = approved_priorities.json()["plan"]
    assert len(plan["slides"]) == 1
    assert sum(slide["duration_seconds"] for slide in plan["slides"]) == 1200
    assert section["section_id"] in plan["slides"][0]["source_section_ids"]

    re_prioritized = client.post(f"/api/presentations/{draft['presentation_id']}/prioritize").json()
    persisted_override = next(s for s in re_prioritized["sections"] if s["section_id"] == section["section_id"])
    assert persisted_override["priority"] == "critical"
    assert persisted_override["mandatory"] is True
    assert persisted_override["user_override"] is True

    client.post(f"/api/presentations/{draft['presentation_id']}/approve-prioritization")
    approved_plan = client.post(f"/api/presentations/{draft['presentation_id']}/approve-plan")
    assert approved_plan.status_code == 200

    blob_objects = {}

    def upload_blob(container, blob_name, path):
        blob_objects[(container, blob_name)] = path.read_bytes()

    def download_blob(container, blob_name):
        return blob_objects[(container, blob_name)]

    monkeypatch.setattr(routes.blob_storage, "is_configured", lambda: True)
    monkeypatch.setattr(routes.blob_storage, "upload_file", upload_blob)
    monkeypatch.setattr(routes.blob_storage, "download_bytes", download_blob)
    export = client.post(f"/api/presentations/{draft['presentation_id']}/export")
    assert export.status_code == 200
    assert len(blob_objects) == 1
    assert next(iter(blob_objects))[0] == routes.settings.azure_storage_container_outputs
    download = client.get(f"/api/presentations/{draft['presentation_id']}/download")
    assert download.status_code == 200
    app.dependency_overrides[require_principal] = lambda: Principal("different-user")
    assert client.get(f"/api/documents/{document_id}").status_code == 404
    app.dependency_overrides[require_principal] = lambda: Principal("test-user")

    output = tmp_path / "export.pptx"
    output.write_bytes(download.content)
    assert len(PptxFile(output).slides) == 1


def test_pdf_section_analysis_retains_page_references(tmp_path, monkeypatch):
    monkeypatch.setattr(routes.settings, "ai_analysis_provider", "rule_based")
    source = tmp_path / "chaptered-report.pdf"
    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "1 SYSTEM ARCHITECTURE\nThis architecture describes the deployed system.")
    pdf.save(source)
    pdf.close()

    document = parse_document("pdf-document", source)
    analysis = analyze_document(document)
    architecture = next(
        section for section in analysis["sections"]
        if section["title"].lower() == "system architecture"
    )
    assert architecture["section_number"] == "1"
    assert architecture["page_start"] == 1
    assert architecture["page_end"] == 1


def test_upload_persists_source_and_extracted_images_through_blob_adapter(client, tmp_path, monkeypatch):
    uploaded = []
    monkeypatch.setattr(routes.blob_storage, "is_configured", lambda: True)
    monkeypatch.setattr(
        routes.blob_storage,
        "upload_file",
        lambda container, name, path: uploaded.append((container, name, path.read_bytes())),
    )
    monkeypatch.setattr(
        routes.blob_storage,
        "upload_bytes",
        lambda container, name, data, content_type: uploaded.append((container, name, data, content_type)),
    )
    project = client.post("/api/projects", json={"title": "Blob Report"}).json()

    response = client.post(
        "/api/documents/upload",
        data={"project_id": project["project_id"]},
        files={
            "file": (
                "report.docx",
                report_with_image_file(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )

    assert response.status_code == 200
    document_id = response.json()["document_id"]
    stored = routes.repository.get_document(document_id, "test-user")["document"]
    assert uploaded[0][0] == "reports"
    assert uploaded[1][0] == "extracted-assets"
    assert stored["storage_ref"]["container"] == "reports"
    assert stored["assets"][0]["container"] == "extracted-assets"
    assert stored["assets"][0]["blob_name"] in uploaded[1][1]
    assert not (tmp_path / "storage" / f"{document_id}.docx").exists()


def test_upload_rejects_oversized_file_without_creating_project_or_leaving_partial_file(
    client,
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(routes.settings, "upload_max_bytes", 16)

    response = client.post(
        "/api/documents/upload",
        files={"file": ("report.docx", b"x" * 17, "application/octet-stream")},
    )

    assert response.status_code == 413
    assert client.get("/api/projects").json()["projects"] == []
    assert list((tmp_path / "storage").glob("*")) == []


def test_missing_foundry_configuration_fails_explicitly_instead_of_falling_back(client, monkeypatch):
    project = client.post("/api/projects", json={"title": "Foundry Required"}).json()
    upload = client.post(
        "/api/documents/upload",
        data={"project_id": project["project_id"]},
        files={"file": ("report.docx", report_file(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    ).json()
    monkeypatch.setattr(routes.settings, "ai_analysis_provider", "foundry_langgraph")
    monkeypatch.setattr(routes.settings, "azure_foundry_endpoint", None)

    response = client.post(f"/api/analysis/{upload['document_id']}")

    assert response.status_code == 502
    assert "Microsoft Foundry is not configured" in response.json()["detail"]


def test_plan_rejects_duration_edits_that_do_not_total_twenty_minutes(client):
    project = client.post("/api/projects", json={"title": "Plan Validation"}).json()
    upload = client.post(
        "/api/documents/upload",
        data={"project_id": project["project_id"]},
        files={"file": ("report.docx", report_file(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    ).json()
    client.post(f"/api/analysis/{upload['document_id']}")
    draft = client.post(f"/api/presentations?document_id={upload['document_id']}").json()
    client.post(f"/api/presentations/{draft['presentation_id']}/prioritize")
    plan = client.post(f"/api/presentations/{draft['presentation_id']}/approve-prioritization").json()["plan"]
    plan["slides"][0]["duration_seconds"] += 1
    response = client.patch(
        f"/api/presentations/{draft['presentation_id']}/plan",
        json={"plan": plan},
    )
    assert response.status_code == 422
