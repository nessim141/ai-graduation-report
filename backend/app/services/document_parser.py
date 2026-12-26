import re
import mimetypes
from pathlib import Path

import fitz
from docx import Document


def parse_document(document_id: str, file_path: Path) -> dict:
    suffix = file_path.suffix.lower()
    if suffix == ".pdf":
        return _parse_pdf(document_id, file_path)
    if suffix == ".docx":
        return _parse_docx(document_id, file_path)
    raise ValueError("Unsupported document format")


def _parse_pdf(document_id: str, file_path: Path) -> dict:
    pages = []
    full_text = []
    assets_by_xref = {}
    with fitz.open(file_path) as pdf:
        for page_number, page in enumerate(pdf, start=1):
            text = page.get_text("text").strip()
            pages.append({
                "heading": f"Page {page_number}",
                "level": 1,
                "content": text,
                "page": page_number,
            })
            if text:
                full_text.append(text)
            for image in page.get_images(full=True):
                xref = image[0]
                if xref in assets_by_xref:
                    assets_by_xref[xref]["page_numbers"].append(page_number)
                    continue
                extracted = pdf.extract_image(xref)
                extension = extracted.get("ext", "bin")
                filename = f"pdf-image-{xref}.{extension}"
                assets_by_xref[xref] = {
                    "asset_id": f"pdf-image-{xref}",
                    "filename": filename,
                    "content_type": mimetypes.guess_type(filename)[0] or "application/octet-stream",
                    "page_numbers": [page_number],
                    "data": extracted["image"],
                }
        metadata = pdf.metadata or {}
        page_count = len(pdf)

    return {
        "document_id": document_id,
        "title": metadata.get("title") or file_path.stem,
        "sections": pages,
        "figures": [
            {key: value for key, value in asset.items() if key != "data"}
            for asset in assets_by_xref.values()
        ],
        "assets": list(assets_by_xref.values()),
        "tables": [],
        "page_count": page_count,
        "text": "\n\n".join(full_text),
    }


def _parse_docx(document_id: str, file_path: Path) -> dict:
    document = Document(file_path)
    sections = []
    section_stack: list[dict] = []
    section_number_pattern = re.compile(r"^\s*((?:\d+\.)*\d+)[.)]?\s+(.+)$")

    for paragraph in document.paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue

        heading_match = re.match(r"Heading\s+(\d+)", paragraph.style.name, re.IGNORECASE)
        if heading_match:
            level = int(heading_match.group(1))
            number_match = section_number_pattern.match(text)
            title = number_match.group(2).strip() if number_match else text
            while section_stack and section_stack[-1]["level"] >= level:
                section_stack.pop()
            section = {
                "section_id": f"section-{len(sections) + 1:03d}",
                "parent_id": section_stack[-1]["section_id"] if section_stack else None,
                "title": title,
                "heading": title,
                "section_number": number_match.group(1) if number_match else None,
                "level": level,
                "page_start": None,
                "page_end": None,
                "content": "",
            }
            sections.append(section)
            section_stack.append(section)
            continue

        if not section_stack:
            section = {
                "section_id": "section-001",
                "parent_id": None,
                "title": "Introduction",
                "heading": "Introduction",
                "section_number": None,
                "level": 1,
                "page_start": None,
                "page_end": None,
                "content": "",
            }
            sections.append(section)
            section_stack.append(section)
        current = section_stack[-1]
        current["content"] = f"{current['content']}\n{text}".strip()

    tables = [
        {"rows": [[cell.text for cell in row.cells] for row in table.rows]}
        for table in document.tables
    ]
    assets = []
    for relation in document.part.rels.values():
        if relation.is_external or not relation.reltype.endswith("/image"):
            continue
        image_part = relation.target_part
        filename = Path(str(image_part.partname)).name
        assets.append({
            "asset_id": f"docx-image-{len(assets) + 1}",
            "filename": filename,
            "content_type": image_part.content_type,
            "page_numbers": [],
            "data": image_part.blob,
        })
    return {
        "document_id": document_id,
        "title": file_path.stem,
        "sections": sections,
        "figures": [
            {key: value for key, value in asset.items() if key != "data"}
            for asset in assets
        ],
        "assets": assets,
        "tables": tables,
        "page_count": None,
        "text": "\n\n".join(section["content"] for section in sections),
    }
