"""
A Tesseract that starts and never answers must not stall a scan or a redaction
for ever, and nothing it should have read may count as read.
"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

import threading
import time

import fitz
import pytest

import text_extractor
from redactor import PDFRedactor, RedactionItem
from security_fixtures import make_image_only_pdf, text_png
from text_extractor import TextExtractor


@pytest.fixture
def stuck(monkeypatch):
    release = threading.Event()
    monkeypatch.setattr("pytesseract.get_tesseract_version", lambda **k: release.wait(12))

    def no_answer(*args, **kwargs):
        raise RuntimeError("Tesseract process timeout")   # what pytesseract raises
    monkeypatch.setattr("pytesseract.image_to_string", no_answer)
    monkeypatch.setattr("pytesseract.image_to_data", no_answer)
    monkeypatch.setattr(text_extractor, "TESSERACT_CHECK_SECONDS", 0.2, raising=False)
    started = time.monotonic()
    yield
    release.set()
    assert time.monotonic() - started < 10, "waited for a Tesseract that never answers"


def _scan(path):
    make_image_only_pdf(path, text_png("Report for Zorro today."))
    return path


def test_the_limit_is_the_dependency_checks():
    from src.services import conversion_service
    assert text_extractor.TESSERACT_CHECK_SECONDS == conversion_service.TESSERACT_CHECK_SECONDS


def test_a_scan_reports_the_page_unread(stuck, tmp_path):
    result = TextExtractor().extract_text_from_pdf(_scan(tmp_path / "scan.pdf"))
    assert result["unread_pages"] == [1]


def test_a_scanned_page_fails_the_redaction(stuck, tmp_path):
    out = tmp_path / "out.pdf"
    ok, message = PDFRedactor().redact_pdf(
        _scan(tmp_path / "scan.pdf"), out, [RedactionItem(1, "Zorro")])
    assert not ok and "Tesseract" in message
    assert not out.exists()


def test_a_picture_on_a_text_page_is_not_verified(stuck, tmp_path):
    src, out = tmp_path / "in.pdf", tmp_path / "out.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Report for Zorro today, with a picture below.")
    page.insert_image(fitz.Rect(72, 100, 400, 500), stream=text_png("Zorro"))
    doc.save(str(src))
    doc.close()
    redactor = PDFRedactor()
    ok, message = redactor.redact_pdf(src, out, [RedactionItem(1, "Zorro")])
    assert ok, message
    assert redactor.verify_redaction_ocr(out, ["Zorro"])[0] is False
    assert redactor.verify_no_hidden_residue(out, ["Zorro"])[0] is False


@pytest.mark.parametrize("error", [OSError("missing"), SystemExit("bad version")])
def test_a_tesseract_that_fails_is_not_available(monkeypatch, error):
    def version(**kwargs):
        raise error
    monkeypatch.setattr("pytesseract.get_tesseract_version", version)
    assert TextExtractor().tesseract_available is False
    assert PDFRedactor()._check_tesseract() is False
