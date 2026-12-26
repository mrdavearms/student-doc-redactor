"""
A page with only a few words of its own was handed to OCR and its own text
thrown away. When OCR returned nothing, a small table with the student's name
in it had no items to offer, and the run reported success with the name still
readable.
"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

from unittest.mock import patch

import fitz
import pytest

from security_fixtures import make_image_only_pdf, text_png
from src.services.deidentification_service import DeidentificationService, DeidentifyRequest
from src.services.detection_service import DetectionService
from src.services.redaction_service import RedactionRequest, RedactionService
from test_redaction_residue import _tesseract_available
from text_extractor import TextExtractor

needs_tesseract = pytest.mark.skipif(not _tesseract_available(), reason="Tesseract not installed")
EMPTY_OCR = {k: [] for k in ("text", "conf", "block_num", "line_num",
                             "left", "top", "width", "height")}


def _table(path, picture=None):
    """'Student | Jane Citizen', 'Year level | 5', with borders."""
    doc = fitz.open()
    page = doc.new_page()
    for row, cells in enumerate((("Student", "Jane Citizen"), ("Year level", "5"))):
        for column, cell in enumerate(cells):
            box = fitz.Rect(60 + 150 * column, 80 + 30 * row, 210 + 150 * column, 110 + 30 * row)
            page.draw_rect(box)
            page.insert_text((box.x0 + 6, box.y0 + 20), cell, fontsize=12)
    if picture:
        page.insert_image(fitz.Rect(60, 320, 400, 420), stream=text_png(
            picture, width=700, height=200, at=(60, 60)))
    doc.save(str(path))
    doc.close()
    return path


def _extract(path, ocr=None):
    if ocr is None:
        return TextExtractor().extract_text_from_pdf(path)
    extractor = TextExtractor()
    extractor.tesseract_available = True
    with patch("text_extractor.pytesseract.image_to_data", return_value=ocr):
        return extractor.extract_text_from_pdf(path)


def _detect(path, ocr=None):
    if ocr is None:
        found = DetectionService("Jane Citizen").detect_all([path])
    else:
        with patch("text_extractor.pytesseract.image_to_data", return_value=ocr):
            found = DetectionService("Jane Citizen").detect_all([path])
    assert not found.failed_documents
    return found.pii_by_document[path]


def _run(kind, folder, path, pii):
    service, request = {"redact": (RedactionService, RedactionRequest),
                        "deidentify": (DeidentificationService, DeidentifyRequest)}[kind]
    return service().execute(request(
        folder_path=folder, student_name="Jane Citizen", documents=[path],
        detected_pii={path: {"matches": pii.matches, "text_data": pii.text_data}},
        user_selections={f"{path}_{i}": True for i in range(len(pii.matches))},
    )).document_results[0]


def _read(path):
    if str(path).endswith(".txt"):
        return path.read_text(encoding="utf-8")
    with fitz.open(str(path)) as doc:
        return "\n".join(p.get_text() for p in doc)


@needs_tesseract
@pytest.mark.parametrize("kind", ["redact", "deidentify"])
@pytest.mark.parametrize("ocr", [EMPTY_OCR, None], ids=["OCR finds nothing", "OCR works"])
def test_the_name_in_a_small_table_goes(tmp_path, kind, ocr):
    path = _table(tmp_path / "table.pdf")
    pii = _detect(path, ocr)
    assert "Jane Citizen" in [m.text for m in pii.matches]
    r = _run(kind, tmp_path, path, pii)
    assert r.success, r.verification_failures
    text = _read(r.output_path)
    assert "Jane" not in text and "Citizen" not in text
    assert "Year level" in text
    assert r.not_fully_checked is False   # lines and boxes hold no words


@needs_tesseract
@pytest.mark.parametrize("kind", ["redact", "deidentify"])
def test_the_table_and_a_picture_are_both_read(tmp_path, kind):
    path = _table(tmp_path / "table.pdf", picture="Zorro Fenwick rang")
    pii = _detect(path)
    text = pii.text_data["pages"][1]["text"]
    assert text.count("Jane Citizen") == 1 and text.count("Zorro Fenwick") == 1
    rows = [(m.text, m.line_num) for m in pii.matches if m.text == "Jane Citizen"]
    assert rows == [("Jane Citizen", 2)]   # its line in the page's own text
    assert pii.text_data["ocr_pages"] == [1]
    r = _run(kind, tmp_path, path, pii)
    assert r.success, r.verification_failures
    assert r.not_fully_checked is False
    assert "Citizen" not in _read(r.output_path)


@needs_tesseract
def test_a_title_page_is_not_a_scan(tmp_path):
    path = tmp_path / "title.pdf"
    doc = fitz.open()
    doc.new_page().insert_text((60, 100), "Report for Jane Citizen", fontsize=16)
    doc.save(str(path))
    doc.close()
    result = _extract(path)
    assert result["pages"][1]["text"].strip() == "Report for Jane Citizen"
    assert result["ocr_pages"] == [] and result["ocr_empty_pages"] == []


@needs_tesseract
@pytest.mark.parametrize("kind", ["redact", "deidentify"])
def test_a_picture_ocr_finds_nothing_in_is_not_called_checked(tmp_path, kind):
    path = _table(tmp_path / "table.pdf", picture="Zorro Fenwick rang")
    pii = _detect(path, EMPTY_OCR)
    r = _run(kind, tmp_path, path, pii)
    assert "Citizen" not in _read(r.output_path or r.quarantine_path)
    assert r.not_fully_checked is True and r.unread_pages == [1]


@pytest.mark.parametrize("kind", ["redact", "deidentify"])
def test_a_scan_ocr_finds_nothing_on_is_not_called_checked(tmp_path, kind):
    """Handwriting, say. An engine that answers has still read nothing."""
    path = tmp_path / "scan.pdf"
    make_image_only_pdf(path, text_png("Billy Bob"))
    pii = _detect(path, EMPTY_OCR)
    r = _run(kind, tmp_path, path, pii)
    assert r.not_fully_checked is True and r.unread_pages == [1]


def test_a_blank_scan_is(tmp_path):
    path = tmp_path / "scan.pdf"
    make_image_only_pdf(path, text_png(""))
    assert _extract(path, EMPTY_OCR)["ocr_empty_pages"] == []


@needs_tesseract
def test_a_scan_with_no_text_of_its_own_reads_as_before(tmp_path):
    path = tmp_path / "scan.pdf"
    make_image_only_pdf(path, text_png("Billy Bob"))
    page = _extract(path)["pages"][1]
    assert page["method"] == "ocr" and page["text"].strip() == "Billy Bob"


def test_a_line_that_only_ocr_saw_is_kept():
    own = "Literacy: Jane\nVSN 123456789"
    read = "Literacy: Jane\nLi\n\nVSN 123456788\nVSN 123456789"
    assert TextExtractor._with_own_text(own, read) == own + "\nLi\nVSN 123456788"
