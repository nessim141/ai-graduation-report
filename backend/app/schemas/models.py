from pydantic import BaseModel, Field


class SourceReference(BaseModel):
    page: int | None = None
    section: str | None = None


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
    slides: list[Slide]
    owner: str | None = None
