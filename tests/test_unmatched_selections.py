"""
A selected item that redaction found nowhere is not a success.

Detection said the item was in the document. If nothing was removed for it,
either the page changed or it was read differently the second time, and only
a person can tell which.
"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

import fitz
import pytest

from security_fixtures import make_image_only_pdf, text_png
from src.core.pii_detector import PIIMatch
from src.services.redaction_service import RedactionRequest, RedactionService
from test_redaction_residue import _tesseract_available

needs_tesseract = pytest.mark.skipif(not _tesseract_available(), reason="Tesseract not installed")


def _pdf(path, lines, extra=None):
    doc = fitz.open()
    page = doc.new_page()
    for y, line in lines:
        page.insert_text((60, y), line, fontsize=12)
    if extra:
        extra(page)
    doc.save(str(path))
    doc.close()
    return path


def _run(path, texts, ocr_pages=(), source="regex", **kw):
    matches = [PIIMatch(text=t, category="Student name", confidence=0.95, page_num=1,
                        line_num=1, context="", source=source) for t in texts]
    results = RedactionService().execute(RedactionRequest(
        folder_path=path.parent, student_name="Nobody Here", documents=[path],
        detected_pii={path: {"matches": matches, "text_data": {"ocr_pages": list(ocr_pages)}}},
        user_selections={f"{path}_{i}": True for i in range(len(matches))}, **kw))
    return results, results.document_results[0]


def _scan(path, text="Report for Zorro today."):
    make_image_only_pdf(path, text_png(text))
    return path


@needs_tesseract
class TestFoundNowhere:

    def test_on_a_text_page(self, tmp_path):
        results, r = _run(_pdf(tmp_path / "a.pdf", [(300, "Report for Zorro today.")]),
                          ["Zorro", "Wilhelmina Fenwick"])
        assert r.success and r.unmatched_selections == 1
        assert r.not_fully_checked and not r.fully_successful
        assert results.successfully_redacted == 0
        assert "NOT FULLY CHECKED" in results.log_content
        warning = " ".join(r.ocr_warnings)
        assert "1 selected item" in warning and "Wilhelmina" not in warning

    def test_on_a_scan(self, tmp_path):
        _, r = _run(_scan(tmp_path / "a.pdf"), ["Zorro", "Wilhelmina"], ocr_pages=[1])
        assert r.unmatched_selections == 1 and r.not_fully_checked

    def test_one_item_offered_twice_counts_once(self, tmp_path):
        _, r = _run(_pdf(tmp_path / "a.pdf", [(300, "Nothing here.")]), ["Wilhelmina"] * 3)
        assert r.unmatched_selections == 1

    def test_an_item_typed_in_for_a_scan(self, tmp_path):
        """Handwriting the teacher can see and OCR cannot."""
        _, r = _run(_scan(tmp_path / "a.pdf"), ["Wilhelmina"], ocr_pages=[1], source="manual")
        assert r.unmatched_selections == 1

    def test_an_item_typed_in_for_every_document(self, tmp_path):
        """Nobody said it was in this one, and its text can be read in full."""
        _, r = _run(_pdf(tmp_path / "a.pdf", [(300, "Report for Zorro today.")]),
                    ["Wilhelmina"], source="manual")
        assert r.unmatched_selections == 0 and not r.not_fully_checked


def _field(page):
    widget = fitz.Widget()
    widget.field_name, widget.field_type = "f1", fitz.PDF_WIDGET_TYPE_TEXT
    widget.rect, widget.field_value = fitz.Rect(60, 400, 300, 420), "Zorro Fenwick"
    page.add_widget(widget)


@needs_tesseract
class TestFoundSomewhere:

    @pytest.mark.parametrize("zones", [False, True])
    @pytest.mark.parametrize("make", [
        lambda p: _pdf(p, [(300, "Report for Zorro Fenwick today.")]),
        lambda p: _pdf(p, [(30, "Zorro Fenwick"), (300, "Only named in the header.")]),
        lambda p: _pdf(p, [(300, "A form about somebody.")], _field),
        lambda p: _pdf(p, [(300, "A picture.")], lambda page: page.insert_image(
            fitz.Rect(60, 320, 400, 420), stream=text_png(
                "Zorro Fenwick", width=700, height=200, at=(60, 60)))),
        lambda p: _pdf(p, [(300, "A picture at the top.")], lambda page: page.insert_image(
            fitz.Rect(60, 5, 330, 60), stream=text_png(
                "Zorro Fenwick", width=700, height=140, at=(60, 40)))),
        lambda p: _scan(p, "Report for Zorro Fenwick today."),
        lambda p: make_image_only_pdf(p, text_png("Zorro Fenwick", at=(150, 60))) or p,
    ], ids=["body", "header", "field", "picture", "picture-in-header", "scan", "scan-header"])
    def test_every_place_counts(self, tmp_path, make, zones):
        path = make(tmp_path / "a.pdf")
        _, r = _run(path, ["Zorro", "Zorro Fenwick", "Fenwick"], redact_header_footer=zones)
        assert r.success, (r.error_message, r.verification_failures)
        assert r.unmatched_selections == 0
        assert not r.not_fully_checked


def test_the_count_reaches_the_screens(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from backend import main
    monkeypatch.setattr(RedactionService, "_verify", lambda self, *a: [])
    doc = _pdf(tmp_path / "a.pdf", [(300, "Nothing here.")])
    monkeypatch.setitem(main._detection_cache, str(doc), {
        "matches": [PIIMatch(text="Wilhelmina", category="Student name", confidence=0.95,
                             page_num=1, line_num=1, context="")],
        "text_data": {"pages": {}, "ocr_pages": []}})
    body = TestClient(main.app).post("/api/redact", json={
        "folder_path": str(tmp_path), "student_name": "Nobody Here",
        "documents": [str(doc)], "selected_keys": [f"{doc}_0"]}).json()
    assert body["document_results"][0]["unmatched_selections"] == 1
    assert body["document_results"][0]["not_fully_checked"] is True
