import re
from typing import Any

from app.schemas.models import ContentTreatment, Priority, ReportSection
from app.services.foundry_agent_service import analyze_with_agent
from app.core.config import settings

SECTION_NUMBER = re.compile(r"^\s*((?:\d+\.)*\d+)[.)]?\s+(.{2,120})$")
SIGNAL_TERMS = {
    "objective": ("objective", "goal", "aim"),
    "technical_contribution": ("architecture", "design", "implementation", "algorithm", "system"),
    "evaluation": ("result", "evaluation", "test", "performance", "metric"),
    "academic_context": ("problem", "method", "methodology", "requirement", "conclusion"),
}


def analyze_document(document: dict[str, Any]) -> dict[str, Any]:
    if settings.ai_analysis_provider == "foundry_langgraph":
        return analyze_with_agent(document)

    extracted = document.get("sections", [])
    if extracted and all(item.get("page") is not None for item in extracted):
        extracted = _split_pdf_pages(extracted)

    report_sections = []
    for index, item in enumerate(extracted, start=1):
        title = str(item.get("title") or item.get("heading") or f"Section {index}").strip()
        content = str(item.get("content") or "").strip()
        score = _importance_score(title, content)
        priority, treatment = _classification(score)
        report_sections.append(ReportSection(
            section_id=str(item.get("section_id") or f"section-{index:03d}"),
            parent_id=item.get("parent_id"),
            title=title,
            section_number=item.get("section_number"),
            page_start=item.get("page_start", item.get("page")),
            page_end=item.get("page_end", item.get("page")),
            summary=_summary(content),
            priority=priority,
            importance_score=score,
            treatment=treatment,
            score_explanation="Initial rule-based estimate from section title and content; review this recommendation.",
            evidence_chunk_ids=[str(item.get("section_id") or f"section-{index:03d}")],
        ))

    content = document.get("text", "").lower()
    domain = _project_domain(content)
    title = document.get("title") or "Graduation project"
    return {
        "document_id": document["document_id"],
        "project_title": title,
        "project_domain": domain,
        "section_count": len(report_sections),
        "analysis_method": "rule_based_initial",
        "review_required": True,
        "sections": [section.model_dump(mode="json") for section in report_sections],
    }


def _split_pdf_pages(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    sections: list[dict[str, Any]] = []
    stack: list[tuple[int, str]] = []

    def add_section(title: str, content: str, page: int, number: str | None = None) -> dict[str, Any]:
        level = number.count(".") + 1 if number else 1
        while stack and stack[-1][0] >= level:
            stack.pop()
        parent_id = stack[-1][1] if stack else None
        section_id = f"section-{len(sections) + 1:03d}"
        section = {
            "section_id": section_id,
            "parent_id": parent_id,
            "title": title,
            "section_number": number,
            "content": content,
            "page_start": page,
            "page_end": page,
        }
        sections.append(section)
        stack.append((level, section_id))
        return section

    for page_item in pages:
        page = int(page_item.get("page", 1))
        lines = str(page_item.get("content", "")).splitlines()
        active = stack[-1][1] if stack else None
        for raw_line in lines:
            line = raw_line.strip()
            if not line:
                continue
            match = SECTION_NUMBER.match(line)
            if match:
                active = add_section(match.group(2).strip(), "", page, match.group(1))["section_id"]
                continue
            if line.isupper() and 4 <= len(line) <= 100 and not line.isdigit():
                active = add_section(line.title(), "", page)["section_id"]
                continue
            if active is None:
                active = add_section("Introduction", "", page)
            section = next(item for item in sections if item["section_id"] == active)
            section["content"] = f"{section['content']} {line}".strip()
            section["page_end"] = page

    return sections or pages


def _importance_score(title: str, content: str) -> float:
    lowered = f"{title} {content}".lower()
    categories = sum(any(term in lowered for term in terms) for terms in SIGNAL_TERMS.values())
    title_signal = any(term in title.lower() for terms in SIGNAL_TERMS.values() for term in terms)
    detail_score = min(len(content.split()) / 140, 1.0)
    return round(min(5.0, 1.5 + categories * 0.65 + (0.45 if title_signal else 0) + detail_score * 0.45), 1)


def _classification(score: float) -> tuple[Priority, ContentTreatment]:
    if score >= 4.3:
        return Priority.CRITICAL, ContentTreatment.DEDICATED_SLIDE
    if score >= 3.5:
        return Priority.HIGH, ContentTreatment.DEDICATED_SLIDE
    if score >= 2.8:
        return Priority.MEDIUM, ContentTreatment.SUPPORTING_CONTENT
    if score >= 2.1:
        return Priority.MEDIUM, ContentTreatment.CONDENSE
    return Priority.LOW, ContentTreatment.EXCLUDE


def _summary(content: str) -> str:
    normalized = " ".join(content.split())
    if not normalized:
        return "No body text was extracted for this section."
    return normalized[:320] + ("..." if len(normalized) > 320 else "")


def _project_domain(text: str) -> str:
    domains = {
        "Artificial intelligence": ("machine learning", "artificial intelligence", "neural network", "llm"),
        "Cloud computing": ("azure", "cloud", "container", "microservice"),
        "Software engineering": ("software", "application", "api", "database", "web"),
        "Data engineering": ("data pipeline", "data warehouse", "etl", "analytics"),
        "Embedded systems": ("sensor", "microcontroller", "embedded", "iot"),
    }
    return max(
        domains,
        key=lambda domain: sum(term in text for term in domains[domain]),
        default="General engineering",
    ) if any(term in text for terms in domains.values() for term in terms) else "General engineering"


def prioritize_sections(sections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_id = {section["section_id"]: section for section in sections}
    for section in sections:
        parent = by_id.get(section.get("parent_id"))
        if parent and section["importance_score"] >= parent["importance_score"] + 0.8:
            section["score_explanation"] += " Its score is elevated because this subsection contains a stronger technical signal than its parent."
    return sections
