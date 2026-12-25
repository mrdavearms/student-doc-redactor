"""
Stored images finer than the 300 DPI render (rule 9).

The residue check leaves a scanned page's image to the render check, which
reads the same picture. That is only true when the render keeps its detail: a
sharp picture on a small page, or a 600 DPI scan, holds small print the render
blurs away.
"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

import io

import fitz
import pytest
from PIL import Image, ImageDraw, ImageFont

from redactor import PDFRedactor, RedactionItem
from test_redaction_residue import _tesseract_available

NAME = "Billy Bloggs"
A4 = (595, 842)
needs_tesseract = pytest.mark.skipif(
    not _tesseract_available(), reason="Tesseract not installed")


def _scan(path, page_size=A4, pixels=(2480, 3508), font_size=60):
    img = Image.new("L", pixels, 255)
    draw, font = ImageDraw.Draw(img), ImageFont.load_default(size=font_size)
    for i, line in enumerate([f"School report for {NAME}", "made good progress this term"]):
        draw.text((200, 600 + 2 * font_size * i), line, fill=0, font=font)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    doc = fitz.open()
    page = doc.new_page(width=page_size[0], height=page_size[1])
    page.insert_image(page.rect, stream=buf.getvalue(), keep_proportion=False)
    doc.save(str(path))
    doc.close()
    return path


def _left_to_the_render(path):
    with fitz.open(str(path)) as doc:
        return bool(PDFRedactor._images_the_render_shows(doc))


@pytest.mark.parametrize("page_size, pixels, skipped", [
    (A4, (2480, 3508), True),                    # an ordinary 300 DPI scan
    (A4, (1240, 1754), True),                    # 150 DPI
    (A4, (2600, 3678), True),                    # a little over, within the slack
    (A4, (4960, 7016), False),                   # 600 DPI
    ((70, 70 * 3508 / 2480), (2480, 3508), False),   # a sharp picture, tiny page
])
def test_only_an_image_the_render_keeps_is_skipped(tmp_path, page_size, pixels, skipped):
    assert _left_to_the_render(_scan(tmp_path / "s.pdf", page_size, pixels)) is skipped


@needs_tesseract
def test_a_name_only_the_stored_pixels_show_fails_the_check(tmp_path):
    pdf = _scan(tmp_path / "s.pdf", (70, 70 * 3508 / 2480))
    # Precondition: the render check cannot read it.
    assert PDFRedactor().verify_redaction_ocr(pdf, [NAME]) == (True, [])
    clean, failures = PDFRedactor().verify_no_hidden_residue(pdf, [NAME])
    assert not clean
    assert "still readable in the image data" in failures[0]


@needs_tesseract
def test_the_redactor_reads_what_the_check_reads(tmp_path):
    """Otherwise such a file could only ever be quarantined."""
    pdf, out = _scan(tmp_path / "s.pdf", (70, 70 * 3508 / 2480)), tmp_path / "out.pdf"
    ok, msg = PDFRedactor().redact_pdf(pdf, out, [RedactionItem(page_num=1, text=NAME)])
    assert ok, msg
    assert PDFRedactor().verify_no_hidden_residue(out, [NAME]) == (True, [])
