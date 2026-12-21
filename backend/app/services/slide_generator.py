from app.schemas.models import Presentation, Slide, SourceReference


TEMPLATE_TITLES = [
    "Title",
    "Agenda",
    "Context",
    "Problem Statement",
    "Objectives",
    "Existing Solutions",
    "Proposed Solution",
    "Requirements",
    "Methodology",
    "Global Architecture",
    "Technologies",
    "Infrastructure",
    "Technical Workflow",
    "Implementation I",
    "Implementation II",
    "Implementation III",
    "Testing",
    "Results",
    "Limitations and Perspectives",
    "Conclusion",
]


def create_outline(document: dict, title: str, language: str = "English") -> Presentation:
    document_title = title or document.get("title") or "Graduation Project"
    slides = []

    for index, slide_title in enumerate(TEMPLATE_TITLES, start=1):
        if slide_title == "Title":
            points = [document_title]
        elif slide_title == "Agenda":
            points = ["Context", "Solution", "Implementation", "Results", "Conclusion"]
        else:
            points = _points_for_slide(slide_title, document)

        slides.append(Slide(
            slide_number=index,
            title=slide_title,
            layout="title" if index == 1 else "architecture" if slide_title in {"Global Architecture", "Technical Workflow"} else "content",
            key_points=points,
            diagram_required=slide_title in {"Global Architecture", "Technical Workflow", "Infrastructure"},
            speaker_notes=f"Present {slide_title.lower()} clearly and connect it to the project report.",
            sources=[SourceReference(section=document_title)] if document.get("sections") else [],
        ))

    return Presentation(
        presentation_id=document["document_id"],
        title=document_title,
        language=language,
        slides=slides,
    )


def _points_for_slide(slide_title: str, document: dict) -> list[str]:
    text = document.get("text", "").strip()
    if not text:
        return [f"Add the main {slide_title.lower()} information from the report."]

    keywords = {
        "Problem Statement": ("problem", "challenge"),
        "Objectives": ("objective", "goal"),
        "Methodology": ("method", "methodology", "approach"),
        "Testing": ("test", "validation", "evaluation"),
        "Results": ("result", "performance", "metric"),
        "Limitations and Perspectives": ("limit", "future", "perspective"),
        "Conclusion": ("conclusion", "summary"),
    }
    terms = keywords.get(slide_title, ())
    sentences = [sentence.strip() for sentence in text.replace("\n", " ").split(".") if sentence.strip()]
    matches = [
        sentence for sentence in sentences
        if any(term in sentence.lower() for term in terms)
    ] if terms else []

    selected = (matches or sentences[:12])[:3]
    return [sentence[:220] for sentence in selected] or [f"Main {slide_title.lower()} content"]
