"""
What the app cannot be sure of, it says: pictures it may not have read in
full, and a selected name spelt in a way no stage may remove by itself. What
it did read, notes included, is not called unchecked. All names are invented.
"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

import io

import fitz
import pytest
from PIL import Image

from security_fixtures import make_image_only_pdf, text_png
from src.services.deidentification_service import DeidentificationService, DeidentifyRequest
from src.services.detection_service import DetectionService
from src.services.redaction_service import RedactionRequest, RedactionService
from test_redaction_residue import _tesseract_available

needs_tesseract = pytest.mark.skipif(not _tesseract_available(), reason="Tesseract not installed")
LONG = "Report for Zorro Quill, who is enjoying reading in class this term."
MODES = ["redact", "deidentify"]


def _pdf(path, add, lines=(LONG,)):
    doc = fitz.open()
    page = doc.new_page()
    for i, line in enumerate(lines):
        page.insert_text((60, 60 + 20 * i), line)
    add(page)
    doc.save(str(path))
    doc.close()
    return path


def _boxes(*values):
    def add(page):
        for i, value in enumerate(values):
            box = fitz.Widget()
            box.field_type, box.field_name = fitz.PDF_WIDGET_TYPE_TEXT, f"box{i}"
            box.field_value, box.rect = value, fitz.Rect(60 + 90 * i, 200, 140 + 90 * i, 220)
            page.add_widget(box)
    return add


def _run(path, mode, student="Zorro Quill"):
    """Detection, then one pathway with every item ticked."""
    found = DetectionService(student).detect_all([path])
    assert not found.failed_documents
    pii = found.pii_by_document[path]
    service, request = ((RedactionService, RedactionRequest) if mode == "redact"
                        else (DeidentificationService, DeidentifyRequest))
    results = service().execute(request(
        folder_path=path.parent, student_name=student, documents=[path],
        detected_pii={path: {"matches": pii.matches, "text_data": pii.text_data}},
        user_selections={f"{path}_{i}": True for i in range(len(pii.matches))}))
    return results.document_results[0], pii, results


def _about(r, start):
    return [w for w in r.ocr_warnings if start in w]


@pytest.mark.parametrize("mode", MODES)
class TestANameOnlyAPersonWouldPutTogether:

    @pytest.mark.parametrize("values", [("Zo", "rro"), ("Zo", "rro Quill"), ("Z", "or", "ro")])
    def test_split_over_neighbouring_boxes(self, tmp_path, mode, values):
        r, _, results = _run(_pdf(tmp_path / "a.pdf", _boxes(*values)), mode)
        assert r.not_fully_checked
        [warning] = _about(r, "Not fully checked")
        assert "page 1" in warning and "Zorro" not in warning
        assert mode == "redact" or "Zorro" not in results.log_content

    @pytest.mark.parametrize("values", [("Zorro", "Quill"), ("Rob", "in class"), ("So", "rro")])
    def test_other_boxes_say_nothing(self, tmp_path, mode, values):
        r, _, _ = _run(_pdf(tmp_path / "a.pdf", _boxes(*values)), mode)
        assert r.success and not r.not_fully_checked and not _about(r, "Not fully checked")

    @pytest.mark.parametrize("line", ["Plan A N N B today.", "T H E  A N N B  P L A N"])
    def test_spaced_letters_with_another_beside_them(self, tmp_path, mode, line):
        """No stage removes "A N N" from "A N N B": it may be "ANNUAL". So say it."""
        lines = ("Ann is enjoying reading in class very much this term.", line)
        r, _, _ = _run(_pdf(tmp_path / "a.pdf", lambda p: None, lines), mode, student="Ann Quill")
        assert r.not_fully_checked and len(_about(r, "Not fully checked")) == 1

    @pytest.mark.parametrize("student, line", [
        ("Ann Quill", "A N N U A L  R E P O R T"),        # an ordinary word
        ("Ann Quill", "T H E  A N N U A L  P L A N"),
        ("Zorro Quill", "Z o r r o Q u i l l is here"),   # removed as one name
        ("Will Young", "w i l l b"),                      # rule 7a
    ])
    def test_spaced_letters_that_are_no_leftover(self, tmp_path, mode, student, line):
        lines = (f"{student} is enjoying reading in class very much this term.", line)
        r, _, _ = _run(_pdf(tmp_path / "a.pdf", lambda p: None, lines), mode, student=student)
        assert r.success and not r.not_fully_checked
