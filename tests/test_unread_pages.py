"""
A page nobody could read must never look like a page with nothing on it.

The extractor used to swallow every OCR error and return "" for the page, and
with Tesseract missing it called a scanned page 'native'. The run then said
"nothing found" about a page that had not been looked at.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

from pathlib import Path
from unittest.mock import patch

import fitz
import pytest

from security_fixtures import make_image_only_pdf, text_png
from text_extractor import TextExtractor
from src.core.pii_detector import PIIMatch
from src.services.redaction_service import RedactionRequest, RedactionService

EMPTY_OCR = {k: [] for k in ("text", "conf", "block_num", "line_num",
                             "left", "top", "width", "height")}
BODY = "Billy Bob has made steady progress this semester in literacy and numeracy."


def _extractor(available=True):
    ex = TextExtractor()
    ex.tesseract_available = available
    return ex


def _scan(path: Path, pages=1) -> Path:
    make_image_only_pdf(path, text_png("Billy Bob"), pages=pages)
    return path


def _text_pdf(path: Path, image=False, text=BODY) -> Path:
    doc = fitz.open()
    page = doc.new_page()
    if text:
        page.insert_text((72, 72), text, fontsize=11)
    if image:
        page.insert_image(fitz.Rect(72, 300, 300, 420), stream=text_png("Billy Bob", 400, 200, (10, 10)))
    doc.save(str(path))
    doc.close()
    return path


class TestExtraction:

    @pytest.mark.parametrize("error", [
        RuntimeError("Tesseract process timeout"),
        OSError("tesseract crashed"),
    ])
    def test_an_ocr_failure_is_an_unread_page(self, tmp_path, error):
        with patch("text_extractor.pytesseract.image_to_data", side_effect=error):
            result = _extractor().extract_text_from_pdf(_scan(tmp_path / "scan.pdf"))
        assert result["unread_pages"] == [1]
        assert result["pages"][1]["method"] == "unread"

    def test_only_the_failed_page_is_listed(self, tmp_path):
        # One at a time, and a page without a word is read upside down too, so
        # the third call is the second page. Side by side: test_parallel_ocr.py.
        with patch("text_extractor.ocr_workers", return_value=1), \
             patch("text_extractor.pytesseract.image_to_data",
                   side_effect=[EMPTY_OCR, EMPTY_OCR, RuntimeError("Tesseract process timeout"),
                                EMPTY_OCR, EMPTY_OCR]):
            result = _extractor().extract_text_from_pdf(_scan(tmp_path / "scan.pdf", pages=3))
        assert result["unread_pages"] == [2]
        assert result["ocr_pages"] == [1, 3]

    def test_missing_tesseract_makes_a_scanned_page_unread_not_native(self, tmp_path):
        result = _extractor(False).extract_text_from_pdf(_scan(tmp_path / "scan.pdf"))
        assert result["unread_pages"] == [1]
        assert result["pages"][1]["method"] == "unread"

    def test_missing_tesseract_does_not_doubt_a_short_text_page(self, tmp_path):
        """A title page is short, but there is nothing on it to OCR."""
        pdf = _text_pdf(tmp_path / "t.pdf", text="Term 3 report")
        result = _extractor(False).extract_text_from_pdf(pdf)
        assert result["unread_pages"] == []
        assert result["pages"][1]["method"] == "native"

    def test_the_short_text_layer_survives_a_failed_ocr(self, tmp_path):
        pdf = _text_pdf(tmp_path / "t.pdf", text="Billy Bob", image=True)
        with patch("text_extractor.pytesseract.image_to_data", side_effect=OSError("x")):
            result = _extractor().extract_text_from_pdf(pdf)
        assert result["unread_pages"] == [1]
        assert "Billy Bob" in result["pages"][1]["text"]

    def test_a_blank_scan_that_was_read_is_not_unread(self, tmp_path):
        with patch("text_extractor.pytesseract.image_to_data", return_value=EMPTY_OCR):
            result = _extractor().extract_text_from_pdf(_scan(tmp_path / "scan.pdf"))
        assert result["unread_pages"] == []
        assert result["ocr_pages"] == [1]

    def test_an_unread_picture_on_a_text_page_counts(self, tmp_path):
        pdf = _text_pdf(tmp_path / "t.pdf", image=True)
        with patch("text_extractor.pytesseract.image_to_data", side_effect=OSError("x")):
            result = _extractor().extract_text_from_pdf(pdf)
        page = result["pages"][1]
        assert page["method"] == "native" and "Billy Bob" in page["text"]
        assert result["unread_pages"] == [1]
        # Told apart, because the de-identified text never includes pictures.
        assert result["unread_image_pages"] == [1]

    def test_a_failed_shared_picture_marks_every_page_it_is_on(self, tmp_path):
        doc = fitz.open()
        xref = 0
        for _ in range(2):
            page = doc.new_page()
            page.insert_text((72, 72), BODY, fontsize=11)
            xref = page.insert_image(fitz.Rect(72, 300, 300, 420), xref=xref,
                                     stream=None if xref else text_png("x", 400, 200, (10, 10)))
        pdf = tmp_path / "t.pdf"
        doc.save(str(pdf))
        doc.close()
        with patch("text_extractor.pytesseract.image_to_data", side_effect=OSError("x")) as ocr:
            result = _extractor().extract_text_from_pdf(pdf)
        assert result["unread_pages"] == [1, 2]
        # Once as it is stored and once as it is shown, not once for each page.
        assert ocr.call_count == 2

    def test_extraction_ocr_has_a_timeout(self, tmp_path):
        with patch("text_extractor.pytesseract.image_to_data", return_value=EMPTY_OCR) as ocr:
            _extractor().extract_text_from_pdf(_scan(tmp_path / "scan.pdf"))
        assert ocr.call_args.kwargs.get("timeout", 0) > 0


def _run(tmp_path, unread, matches=()):
    doc = _text_pdf(tmp_path / "report.pdf")
    service = RedactionService()
    service._redactor.verify_redaction_ocr = lambda path, texts: (True, [])
    service._redactor.verify_no_hidden_residue = lambda path, texts: (True, [])
    return service.execute(RedactionRequest(
        folder_path=tmp_path, student_name="Billy Bob", documents=[doc],
        detected_pii={doc: {"matches": list(matches), "text_data": {
            "pages": {}, "ocr_pages": [], "unread_pages": unread}}},
        user_selections={f"{doc}_{i}": True for i in range(len(matches))},
    ))


class TestServiceNeverCallsItClean:

    MATCH = PIIMatch(text="Billy Bob", category="Student name", confidence=0.95,
                     page_num=1, line_num=1, context="")

    @pytest.mark.parametrize("matches", [(), (MATCH,)])
    def test_unread_pages_reach_the_result_and_the_log(self, tmp_path, matches):
        results = _run(tmp_path, [2, 3], matches)
        r = results.document_results[0]
        assert r.not_fully_checked is True
        assert r.unread_pages == [2, 3]
        assert r.fully_successful is False
        assert results.successfully_redacted == 0
        assert any("could not be read" in w for w in r.ocr_warnings)
        assert "NOT FULLY CHECKED: pages 2, 3 could not be read" in results.log_content

    def test_a_fully_read_document_is_unchanged(self, tmp_path):
        results = _run(tmp_path, [], (self.MATCH,))
        r = results.document_results[0]
        assert r.success and r.fully_successful
        assert r.not_fully_checked is False and r.unread_pages == []
        assert results.successfully_redacted == 1
        assert "NOT FULLY CHECKED" not in results.log_content
