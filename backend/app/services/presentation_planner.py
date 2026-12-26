from typing import Any

from app.schemas.models import PresentationPlan, SlidePlanItem

SLIDE_BLUEPRINT = [
    ("Project Overview", "defense summary", 1200),
]
PRIORITY_ORDER = {"critical": 4, "high": 3, "medium": 2, "low": 1}
TREATMENT_ORDER = {
    "dedicated_slide": 4,
    "supporting_content": 3,
    "condense": 2,
    "exclude": 1,
}


def create_plan(title: str, sections: list[dict[str, Any]]) -> PresentationPlan:
    prioritized = sorted(
        (section for section in sections if section["treatment"] != "exclude" or section.get("mandatory")),
        key=lambda section: (
            section.get("mandatory", False),
            section.get("user_override", False),
            PRIORITY_ORDER.get(section.get("priority", "low"), 0),
            TREATMENT_ORDER.get(section.get("treatment", "exclude"), 0),
            section.get("importance_score", 0),
        ),
        reverse=True,
    )
    section_ids = [section["section_id"] for section in prioritized]
    section_titles = {section["section_id"]: section["title"] for section in prioritized}

    plan_items = []
    for index, (slide_title, visual_type, duration) in enumerate(SLIDE_BLUEPRINT, start=1):
        slide_title = title
        objective = "Summarize the project's problem, approach, key results, and conclusion on one slide."
        source_ids = section_ids
        messages = [section_titles[section_id] for section_id in source_ids[:5]] or [title]

        plan_items.append(SlidePlanItem(
            slide_number=index,
            title=slide_title,
            objective=objective,
            source_section_ids=source_ids,
            key_messages=messages,
            visual_type=visual_type,
            visual_description=f"Use a restrained {visual_type} to support the spoken explanation.",
            speaker_notes_objective=objective,
            duration_seconds=duration,
        ))

    return PresentationPlan(slides=plan_items)
