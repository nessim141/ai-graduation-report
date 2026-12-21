from pathlib import Path

import fitz
from docx import Document

from app.core.config import settings


def parse_document(document_id: str, file_path: Path) -> dict:
    suffix = file_path.suffix.lower()
    if suffix == ".pdf":
        return _parse_pdf(document_id, file_path)
    if suffix == ".docx":
        return _parse_docx(document_id, file_path)
    raise ValueError("Unsupported document format")


def _parse_pdf(document_id: str, file_path: Path) -> dict:
    sections = []
    full_text = []

    with fitz.open(file_path) as pdf:
        for page_number, page in enumerate(pdf, start=1):
            text = page.get_text("text").strip()
            if text:
                sections.append({
                    "heading": f"Page {page_number}",
                    "level": 2,
                    "content": text,
                    "page": page_number,
                })
                full_text.append(text)

        metadata = pdf.metadata or {}

    return {
        "document_id": document_id,
        "title": metadata.get("title") or file_path.stem,
        "sections": sections,
        "figures": [],
        "tables": [],
        "page_count": len(sections),
        "text": "\n\n".join(full_text),
    }


def _parse_docx(document_id: str, file_path: Path) -> dict:
    document = Document(file_path)
    sections = []

    for paragraph in document.paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue
        level = 1 if paragraph.style.name.startswith("Heading") else 2
        sections.append({
            "heading": paragraph.style.name,
            "level": level,
            "content": text,
        })

    tables = [
        {
            "rows": [[cell.text for cell in row.cells] for row in table.rows],
        }
        for table in document.tables
    ]

    return {
        "document_id": document_id,
        "title": file_path.stem,
        "sections": sections,
        "figures": [],
        "tables": tables,
        "page_count": None,
        "text": "\n\n".join(section["content"] for section in sections),
    }
