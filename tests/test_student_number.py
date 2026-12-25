"""Victorian Student Number: nine digits, found only when labelled.

All numbers here are invented.
"""
import ast
import io
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

import fitz
import pytest
from PIL import Image, ImageDraw, ImageFont

from pii_detector import PIIDetector
from pii_orchestrator import PIIOrchestrator

CATEGORY = "Student number"
NUMBER = "123456789"
GROUPED = "123 456 789"


def _found(text, engine=None):
    engine = engine or PIIDetector("Jane Citizen")
    return [m for m in engine.detect_pii_in_text(text, 1) if m.category == CATEGORY]


@pytest.mark.parametrize("text", [
    "VSN 123456789",
    "VSN: 123456789",
    "vsn:123456789",
    "V.S.N. 123456789",
    "VSN - 123456789",
    "VSN – 123456789",
    "VSN # 123456789",
    "VSN No. 123456789",
    "VSN No 123456789",
    "VSN Number: 123456789",
    "Victorian Student Number: 123456789",
    "VICTORIAN STUDENT NUMBER 123456789",
    "Victorian Student Number (VSN): 123456789",
    "Victorian Student No.: 123456789",
    "Student number: 123456789",
    "Student Number 123456789",
    "Student No: 123456789",
    "Student No. 123456789",
    "Student ID: 123456789",
    "Student ID Number: 123456789",
    "Student ID No. 123456789",
    "VSN:        123456789    Year level: 5",
    "VSN: 123456789.",
    "(VSN: 123456789)",
])
def test_label_forms_match(text):
    assert [m.text for m in _found(text)] == [NUMBER]


def test_grouped_digits_are_one_match():
    matches = _found("VSN: 123 456 789")
    assert [(m.text, m.line_num, m.confidence) for m in matches] == [(GROUPED, 1, 0.95)]


@pytest.mark.parametrize("text", [
    "VSN:\n123456789",
    "VSN\n123456789\nName\nJane",
    "Victorian Student Number\n123 456 789",
    "Victorian Student\nNumber: 123456789",
    "Student number:\n  123456789",
    "VSN\n: 123456789",
    "VSN\u2028123456789",
])
def test_value_in_the_next_cell_or_line(text):
    matches = _found(text)
    assert len(matches) == 1
    assert matches[0].text in (NUMBER, GROUPED)


def test_next_line_match_reports_the_number_line():
    assert [m.line_num for m in _found("Name: Jane\nVSN:\n123456789")] == [3]


@pytest.mark.parametrize("text", [
    "VSN: 12345678",
    "VSN: 1234567890",
    "VSN: 123 456 7890",
    "VSN: 123 456 789 0",
    "VSN: 123456789A",
    "VSN: 123456789.50",
    "Student number: 123,456,789",
    "Student number: $123456789",
    "123456789",
    "123 456 789",
    "Invoice 123456789 was paid",
    "ABN 12 345 678 901",
    "Student number is recorded on the enrolment form, ref 123456789",
    "Student number:\nSee the office\n123456789",
    "Student number:\n\n\n123456789",
    "Student phone 0412 345 678",
    "Student ID: 0412 345 678",
    "Students numbered 123456789",
    "Student Nominations 123456789",
    "AVSN 123456789",
])
def test_does_not_match(text):
    assert _found(text) == []


def test_a_following_date_column_does_not_hide_the_number():
    assert [m.text for m in _found("VSN: 123 456 789 12/03/2015")] == [GROUPED]


def test_orchestrator_keeps_exactly_one_row():
    orchestrator = PIIOrchestrator("Jane Citizen", require_ner=True)
    for text, value in (("VSN: 123456789", NUMBER),
                        ("Student ID: 123 456 789", GROUPED),
                        ("Victorian Student Number\n123456789", NUMBER)):
        rows = [m for m in orchestrator.detect_pii_in_text(text, 1)
                if re.sub(r"\D", "", m.text) == NUMBER]
        assert [(m.text, m.category) for m in rows] == [(value, CATEGORY)], text


def test_the_label_itself_is_not_offered_as_a_name():
    orchestrator = PIIOrchestrator("Jane Citizen", require_ner=True)
    for text in ("VSN: 123456789", "Enrolment record\nVSN: 246813579"):
        assert "VSN" not in [m.text for m in orchestrator.detect_pii_in_text(text, 1)]


def _fixture_strings():
    here = Path(__file__).parent
    for path in sorted(here.glob("*.py")):
        if path.name == Path(__file__).name:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                yield path.name, node.value


def test_no_new_match_in_existing_fixtures():
    """Over every string in the other tests, a match needs a label in front."""
    label = re.compile(r"(?i)(vsn|v\.s\.n|student\s+(number|no\b|i\.?d\b))")
    detector = PIIDetector("Jane Citizen")
    seen = 0
    for name, text in _fixture_strings():
        seen += 1
        if _found(text, detector):
            assert label.search(text), (name, text)
    assert seen > 1000


# ── End to end, both pathways ────────────────────────────────────────────

LINES = [
    "Student support report for Jane Citizen",
    "VSN: 123 456 789",
    "Student number: 987654321",
    "Jane reads well and enjoys group work in class.",
]
SCAN = ["Enrolment record", "VSN: 246813579"]
DIGITS = ("123456789", "987654321", "246813579")


def _tesseract_available():
    try:
        import pytesseract
        pytesseract.get_tesseract_version()
        return True
    except Exception:
        return False


def _png(lines):
    font = ImageFont.load_default(size=56)
    img = Image.new("RGB", (1700, 400), "white")
    draw = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        draw.text((120, 100 + i * 110), line, fill="black", font=font)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _digits_only(text):
    return re.sub(r"\s", "", text)


@pytest.fixture(scope="module")
def detected(tmp_path_factory):
    from src.services.detection_service import DetectionService
    folder = tmp_path_factory.mktemp("student_number")
    doc = fitz.open()
    page = doc.new_page()
    for i, line in enumerate(LINES):
        page.insert_text((60, 72 + i * 20), line, fontsize=11)
    scan = doc.new_page()
    scan.insert_image(fitz.Rect(0, 0, scan.rect.width, scan.rect.width * 400 / 1700),
                      stream=_png(SCAN))
    path = folder / "report.pdf"
    doc.save(str(path))
    doc.close()

    results = DetectionService("Jane Citizen").detect_all([path])
    assert results.failed_documents == []
    detected_pii, selections = {}, {}
    for document in results.documents:
        pii = results.pii_by_document[document]
        detected_pii[document] = {"matches": pii.matches, "text_data": pii.text_data}
        for i in range(len(pii.matches)):
            selections[f"{document}_{i}"] = True
    return folder, results.documents, detected_pii, selections


@pytest.mark.skipif(not _tesseract_available(), reason="Tesseract not installed")
class TestBothPathways:

    def test_all_three_numbers_are_offered_once(self, detected):
        _, docs, detected_pii, _ = detected
        rows = [_digits_only(m.text) for m in detected_pii[docs[0]]["matches"]
                if _digits_only(m.text) in DIGITS]
        assert sorted(rows) == sorted(DIGITS)

    def test_redact_pathway(self, detected):
        import pytesseract
        from src.services.redaction_service import RedactionRequest, RedactionService
        folder, docs, detected_pii, selections = detected
        results = RedactionService().execute(RedactionRequest(
            folder_path=folder, student_name="Jane Citizen", documents=list(docs),
            detected_pii=detected_pii, user_selections=selections,
            custom_output_path=folder / "redacted"))

        [r] = results.document_results
        assert r.success, (r.verification_failures, r.error_message)
        assert r.verification_failures == []
        with fitz.open(str(r.output_path)) as doc:
            layer = "".join(page.get_text() for page in doc)
            pix = doc[1].get_pixmap(dpi=300)
        scanned = pytesseract.image_to_string(Image.open(io.BytesIO(pix.tobytes("png"))))
        assert "VSN:" in layer and "Student number:" in layer
        assert "VSN" in scanned
        for digits in DIGITS:
            assert digits not in _digits_only(layer + scanned)

    def test_deidentify_pathway(self, detected):
        from src.services.deidentification_service import (
            DeidentificationService, DeidentifyRequest,
        )
        folder, docs, detected_pii, selections = detected
        results = DeidentificationService().execute(DeidentifyRequest(
            folder_path=folder, student_name="Jane Citizen", documents=list(docs),
            detected_pii=detected_pii, user_selections=selections,
            custom_output_path=folder / "deidentified"))

        [r] = results.document_results
        assert r.success, (r.verification_failures, r.error_message)
        assert r.verification_failures == []
        text = Path(r.output_path).read_text(encoding="utf-8")
        assert text.count("VSN:") == 2
        assert "Student number:" in text
        for digits in DIGITS:
            assert digits not in _digits_only(text)
