from enum import Enum

from pydantic import BaseModel, Field, model_validator


class Priority(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class ContentTreatment(str, Enum):
    DEDICATED_SLIDE = "dedicated_slide"
    SUPPORTING_CONTENT = "supporting_content"
    CONDENSE = "condense"
    EXCLUDE = "exclude"


class ReportSection(BaseModel):
    section_id: str
    parent_id: str | None = None
    title: str
    section_number: str | None = None
    page_start: int | None = None
    page_end: int | None = None
    summary: str
    priority: Priority
    importance_score: float = Field(ge=0, le=5)
    treatment: ContentTreatment
    score_explanation: str
    evidence_chunk_ids: list[str] = Field(default_factory=list)
    mandatory: bool = False
    user_override: bool = False
    user_instructions: str | None = None


class SectionUpdate(BaseModel):
    section_id: str
    priority: Priority | None = None
    treatment: ContentTreatment | None = None
    mandatory: bool | None = None
    user_instructions: str | None = None


class PrioritizationUpdate(BaseModel):
    sections: list[SectionUpdate]


class ProjectCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class Project(BaseModel):
    project_id: str
    title: str
    status: str = "created"
    created_at: str


class SlidePlanItem(BaseModel):
    slide_number: int = Field(ge=1, le=1)
    title: str
    objective: str
    source_section_ids: list[str] = Field(default_factory=list)
    key_messages: list[str] = Field(default_factory=list)
    visual_type: str
    visual_description: str = ""
    speaker_notes_objective: str = ""
    duration_seconds: int = Field(gt=0)


class PresentationPlan(BaseModel):
    total_slides: int = 1
    target_duration_seconds: int = 1200
    slides: list[SlidePlanItem]

    @model_validator(mode="after")
    def validate_plan(self):
        if self.total_slides != 1:
            raise ValueError("Presentation must contain exactly 1 slide.")
        if len(self.slides) != 1:
            raise ValueError("Exactly 1 slide entry is required.")
        if sorted(slide.slide_number for slide in self.slides) != [1]:
            raise ValueError("Slide number must be 1.")
        if sum(slide.duration_seconds for slide in self.slides) != 1200:
            raise ValueError("Slide durations must total exactly 1200 seconds.")
        return self


class PresentationPlanUpdate(BaseModel):
    plan: PresentationPlan


class SourceReference(BaseModel):
    page: int | None = None
    section: str | None = None
    chunk_id: str | None = None


class Slide(BaseModel):
    slide_number: int
    title: str
    layout: str = "content"
    key_points: list[str] = Field(default_factory=list)
    diagram_required: bool = False
    speaker_notes: str = ""
    sources: list[SourceReference] = Field(default_factory=list)


class Presentation(BaseModel):
    presentation_id: str
    title: str
    language: str = "English"
    theme: str = "professional"
    slides: list[Slide] = Field(default_factory=list)
    owner: str | None = None
