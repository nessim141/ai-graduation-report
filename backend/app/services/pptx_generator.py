from pathlib import Path

from pptx import Presentation as PptxPresentation
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

from app.schemas.models import Presentation


def generate_pptx(presentation: Presentation, output_path: Path) -> Path:
    ppt = PptxPresentation()
    ppt.slide_width = Inches(13.333)
    ppt.slide_height = Inches(7.5)

    for slide_data in presentation.slides:
        slide = ppt.slides.add_slide(ppt.slide_layouts[5])

        title_shape = slide.shapes.title
        title_shape.text = slide_data.title
        title_shape.text_frame.paragraphs[0].font.size = Pt(28)

        body = slide.shapes.add_textbox(Inches(1), Inches(1.6), Inches(11.3), Inches(4.8))
        text_frame = body.text_frame
        text_frame.clear()

        for index, point in enumerate(slide_data.key_points):
            paragraph = text_frame.paragraphs[0] if index == 0 else text_frame.add_paragraph()
            paragraph.text = point
            paragraph.level = 0
            paragraph.font.size = Pt(20)
            paragraph.space_after = Pt(12)

        if slide_data.diagram_required:
            diagram = slide.shapes.add_shape(
                1,
                Inches(9.8),
                Inches(5.7),
                Inches(2.2),
                Inches(0.9),
            )
            diagram.text = "Diagram"

        note_parts = [slide_data.speaker_notes] if slide_data.speaker_notes else []
        if slide_data.sources:
            citations = []
            for source in slide_data.sources:
                location = f"page {source.page}" if source.page is not None else "report"
                if source.section:
                    location = f"{location}, {source.section}"
                if source.chunk_id:
                    location = f"{location} [{source.chunk_id}]"
                citations.append(location)
            note_parts.append("Sources: " + "; ".join(dict.fromkeys(citations)))
        if note_parts:
            slide.notes_slide.notes_text_frame.text = "\n\n".join(note_parts)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    ppt.save(output_path)
    return output_path
