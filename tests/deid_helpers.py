"""Shared by the de-identify tests: a synthetic PDF, matches, and a run over them."""
import fitz

from src.core.pii_detector import PIIMatch
from src.core.text_extractor import TextExtractor
from src.services.deidentification_service import DeidentificationService, DeidentifyRequest

# Has the ligatures, combining accents and soft hyphens the base fonts lack.
UNICODE_FONT = "/System/Library/Fonts/Supplemental/Arial Unicode.ttf"


def pdf(path, lines, font=None):
    doc = fitz.open()
    page = doc.new_page()
    kwargs = {"fontname": "uni", "fontfile": font} if font else {}
    for i, line in enumerate(lines):
        page.insert_text((60, 120 + i * 26), line, fontsize=12, **kwargs)
    doc.save(str(path))
    doc.close()
    return path


def person(text, category="Person name (NER)", **kw):
    return PIIMatch(text=text, category=category, confidence=0.95, page_num=1,
                    line_num=1, context=text, **kw)


def request(folder, matches_by_doc, student="Zorro Quill", text_data=None, **kw):
    detected = {doc: {"matches": matches, "text_data": text_data
                      or TextExtractor().extract_text_from_pdf(doc)}
                for doc, matches in matches_by_doc.items()}
    return DeidentifyRequest(
        folder_path=folder, student_name=student, documents=list(matches_by_doc),
        detected_pii=detected,
        user_selections={f"{d}_{i}": True for d, ms in matches_by_doc.items()
                         for i in range(len(ms))}, **kw)


def run(folder, matches_by_doc, **kw):
    return DeidentificationService().execute(request(folder, matches_by_doc, **kw))
