"""
Scanned pages with a /Rotate entry, as photocopiers write them.

Rebuilding such a page used to place the picture sideways or upside down and
cut it off, and the run still reported success.
"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

import io

import fitz
import pytest
import pytesseract
from PIL import Image, ImageDraw, ImageFont

from redactor import PDFRedactor, RedactionItem
from test_redaction_residue import _tesseract_available

pytestmark = pytest.mark.skipif(not _tesseract_available(), reason="Tesseract not installed")

NAME = "Billy Bloggs"
NUMBERS = ("one two three four five six seven eight nine ten eleven twelve "
           "thirteen fourteen fifteen").split()
BODY = [f"Paragraph {n} of the body text" for n in NUMBERS]


def _rotated_scan(path, rotation, crop):
    """A page that reads upright when shown, stored turned."""
    upright = Image.new("L", (2480, 3508), 255)
    draw, font = ImageDraw.Draw(upright), ImageFont.load_default(size=60)
    draw.text((250, 200), "LETTERHEAD of the school", fill=0, font=font)
    draw.text((250, 500), f"Report for {NAME} this term", fill=0, font=font)
    for i, line in enumerate(BODY):
        draw.text((250, 700 + 150 * i), line, fill=0, font=font)
    draw.text((250, 3350), "FOOTNOTE at the bottom", fill=0, font=font)
    buf = io.BytesIO()
    upright.rotate(rotation, expand=True).save(buf, "PNG")
    w, h = (595, 842) if rotation in (0, 180) else (842, 595)
    doc = fitz.open()
    page = doc.new_page(width=w, height=h)
    page.insert_image(page.rect, stream=buf.getvalue(), keep_proportion=False)
    if crop:
        page.set_cropbox(fitz.Rect(10, 12, w - 14, h - 8))
    page.set_rotation(rotation)
    doc.save(str(path))
    doc.close()


def _render(path):
    with fitz.open(str(path)) as doc:
        return Image.open(io.BytesIO(doc[0].get_pixmap(dpi=300).tobytes("png"))).convert("L")


@pytest.mark.parametrize("crop", [False, True])
@pytest.mark.parametrize("zones", [False, True])
@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_the_page_stays_upright_and_complete(tmp_path, rotation, zones, crop):
    src, out = tmp_path / "in.pdf", tmp_path / "out.pdf"
    _rotated_scan(src, rotation, crop)
    ok, msg = PDFRedactor().redact_pdf(
        src, out, [RedactionItem(page_num=1, text=NAME)], redact_header_footer=zones)
    assert ok, msg

    before, after = _render(src), _render(out)
    assert after.size == before.size
    text = pytesseract.image_to_string(after)
    for line in BODY + ["Report for", "this term"]:
        assert line in text
    assert "Billy" not in text and "Bloggs" not in text
    assert ("LETTERHEAD" in text) is not zones
    assert ("FOOTNOTE" in text) is not zones
    # The bands run across the top and the bottom as shown, edge to edge.
    w, h = after.size
    for y in (0.03, 0.10, 0.95, 0.98):
        row = after.crop((int(w * 0.02), int(h * y), int(w * 0.98), int(h * y) + 1))
        assert (max(row.tobytes()) < 60) is zones

    redactor = PDFRedactor()
    assert redactor.verify_redaction(out, NAME)[0]
    assert redactor.verify_redaction_ocr(out, [NAME]) == (True, [])
    assert redactor.verify_no_hidden_residue(out, [NAME]) == (True, [])


@pytest.mark.parametrize("crop", [False, True])
@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_zones_on_a_text_page_reach_the_edges(tmp_path, rotation, crop):
    """With a crop box as well, a strip of letterhead was left showing."""
    src, out = tmp_path / "in.pdf", tmp_path / "out.pdf"
    doc = fitz.open()
    page = doc.new_page(width=600, height=800)
    page.insert_text((300, 400), "middle")
    if crop:
        page.set_cropbox(fitz.Rect(10, 12, 586, 792))
    page.set_rotation(rotation)
    doc.save(str(src))
    doc.close()
    assert PDFRedactor().redact_pdf(src, out, [], redact_header_footer=True)[0]
    after = _render(out)
    w, h = after.size
    for y in (1, int(h * 0.11), int(h * 0.93), h - 2):
        assert max(after.crop((1, y, w - 1, y + 1)).tobytes()) < 60
    assert min(after.crop((0, int(h * 0.13), w, int(h * 0.2))).tobytes()) == 255
    with fitz.open(str(out)) as doc:
        assert "middle" in doc[0].get_text()
        assert doc[0].rotation == rotation


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_the_black_box_covers_the_name_on_a_cropped_page(tmp_path, rotation):
    """The box was drawn out of place by the crop's offset."""
    src, out = tmp_path / "in.pdf", tmp_path / "out.pdf"
    doc = fitz.open()
    page = doc.new_page(width=600, height=800)
    page.insert_text((200, 300), f"Hello {NAME} there")
    page.set_cropbox(fitz.Rect(40, 60, 580, 790))
    page.set_rotation(rotation)
    where = page.search_for(NAME)[0]
    inner = fitz.Rect(where.x0 + 2, where.y0 + 4, where.x1 - 2, where.y1 - 4)
    shown = inner * page.rotation_matrix * fitz.Matrix(300 / 72, 300 / 72)
    doc.save(str(src))
    doc.close()
    assert PDFRedactor().redact_pdf(src, out, [RedactionItem(page_num=1, text=NAME)])[0]
    after = _render(out)
    assert max(after.crop([int(v) for v in shown]).tobytes()) < 60
    with fitz.open(str(out)) as doc:
        assert doc[0].get_text().split() == ["Hello", "there"]
