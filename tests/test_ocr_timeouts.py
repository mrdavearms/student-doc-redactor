"""No Tesseract call may hang a run, and a timeout is never a pass."""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

import ast
from pathlib import Path
from unittest.mock import patch

import fitz
import pytest

from redactor import PDFRedactor, RedactionItem
from security_fixtures import make_image_only_pdf, make_searchable_scan_pdf, text_png

CORE = Path(__file__).parent.parent / "src" / "core"
TIMEOUT = RuntimeError("Tesseract process timeout")   # what pytesseract raises


@pytest.mark.parametrize("name", ["redactor.py", "text_extractor.py"])
def test_every_ocr_call_has_a_timeout(name):
    calls = [n for n in ast.walk(ast.parse((CORE / name).read_text(encoding="utf-8")))
             if isinstance(n, ast.Call) and getattr(n.func, "attr", "").startswith("image_to_")]
    assert calls
    missing = [n.lineno for n in calls if "timeout" not in {k.arg for k in n.keywords}]
    assert missing == []


@pytest.fixture
def scan(tmp_path):
    path = tmp_path / "scan.pdf"
    make_image_only_pdf(path, text_png("Joe Bloggs"))
    return path


def test_the_render_check_fails_closed(scan):
    with patch("redactor.pytesseract.image_to_string", side_effect=TIMEOUT) as ocr:
        clean, failures = PDFRedactor().verify_redaction_ocr(scan, ["Joe"])
    assert ocr.call_args.kwargs["timeout"] > 0
    assert clean is False and "timeout" in failures[0]


def test_the_stored_image_check_fails_closed(tmp_path):
    pdf = tmp_path / "s.pdf"
    make_searchable_scan_pdf(pdf, text_png("Joe Bloggs"), "Joe Bloggs", fitz.Rect(70, 430, 300, 460))
    with patch("redactor.pytesseract.image_to_string", side_effect=TIMEOUT) as ocr:
        clean, failures = PDFRedactor().verify_no_hidden_residue(pdf, ["Joe"])
    assert ocr.call_args.kwargs["timeout"] > 0
    assert clean is False and failures


def test_a_timeout_while_redacting_a_scan_leaves_no_output(scan, tmp_path):
    out = tmp_path / "out.pdf"
    with patch("redactor.pytesseract.image_to_data", side_effect=TIMEOUT) as ocr:
        ok, _ = PDFRedactor().redact_pdf(scan, out, [RedactionItem(page_num=1, text="Joe")])
    assert ocr.call_args.kwargs["timeout"] > 0
    assert ok is False and not out.exists()
