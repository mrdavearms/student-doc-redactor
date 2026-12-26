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


# ── A line is a repeat only of one line, exactly ────────────────────────

@pytest.mark.parametrize("own,read", [
    ("Medicare\n2123 45670 1", "Medicare 2123 45670 1"),     # label and number together
    ("VSN 123456789", "VSN 123-456-789"),
    ("Jane\nCitizen", "Jane Citizen"),
    ("Literacy", "Li"),
])
def test_a_line_that_differs_from_every_one_line_is_kept(own, read):
    assert TextExtractor._with_own_text(own, read) == own + "\n" + read


def test_a_repeat_of_part_of_one_line_is_not():
    own = "Student:  Jane Citizen, Year 5\nx"
    assert TextExtractor._with_own_text(own, "Jane Citizen,\nStudent: Jane  Citizen, Year 5") == own


# ── Labels in one cell, values in the next ──────────────────────────────

@pytest.mark.parametrize("label,number,category", [
    ("NDIS number", "430 123 456", "NDIS number"), ("NDIS:", "430123456", "NDIS number"),
    ("ABN", "12 345 678 901", "ABN"), ("Passport No.", "PA1234567", "Passport number"),
])
@pytest.mark.parametrize("gap", ["\n", "\n\n", "\n  "])
def test_a_number_in_the_cell_after_its_label(label, number, category, gap):
    from pii_detector import PIIDetector
    text = f"Record\n{label}{gap}{number}\nYear 5"
    found = [(m.text, m.line_num) for m in PIIDetector("Jane Citizen").detect_pii_in_text(text, 1)
             if m.category == category]
    assert found == [(number, text[:text.index(number)].count("\n") + 1)]


def test_a_number_further_on_is_not_the_labels():
    from pii_detector import PIIDetector
    for text in ("NDIS plan\n430 123 456", "ABN\nSee below\n12 345 678 901",
                 "Passport\n\n\nPA1234567", "NDIS\nroom 430 123 456"):
        assert not [m for m in PIIDetector("Jane Citizen").detect_pii_in_text(text, 1)
                    if m.category in ("NDIS number", "ABN", "Passport number")], text


# ── A picture OCR found nothing in ──────────────────────────────────────

LONG = "The reading program continued across the whole of term three this year."


def _page(path, text, *pictures):
    """`pictures` are (words, width in points); each is a third as high."""
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((60, 60), text)
    y = 90
    for words, width in pictures:
        page.insert_image(fitz.Rect(60, y, 60 + width, y + width / 3), stream=text_png(
            words, width=900, height=300, at=(60, 100)))
        y += width / 3 + 20
    doc.save(str(path))
    doc.close()
    return path


@needs_tesseract
@pytest.mark.parametrize("text", ["Jane Citizen", LONG], ids=["short page", "long page"])
class TestPictures:

    def _empty(self, path, ocr=EMPTY_OCR):
        return _extract(path, ocr)["ocr_empty_pages"]

    def test_a_large_one_with_something_on_it(self, tmp_path, text):
        assert self._empty(_page(tmp_path / "a.pdf", text, ("Zorro", 450))) == [1]

    def test_one_of_two(self, tmp_path, text):
        """Only the second cannot be read; the first says nothing about it."""
        import pytesseract
        real = pytesseract.image_to_data

        def ocr(img, **kw):
            answer = real(img, **kw)
            words = "".join(answer["text"])
            if "Zorro" in words and "Fenwick" not in words:
                return EMPTY_OCR
            for i, word in enumerate(answer["text"]):   # the page as a whole
                if "Zorro" in word:
                    answer["text"][i] = ""
            return answer
        path = _page(tmp_path / "a.pdf", text, ("Fenwick", 450), ("Zorro", 440))
        with patch("text_extractor.pytesseract.image_to_data", side_effect=ocr):
            result = TextExtractor().extract_text_from_pdf(path)
        assert result["ocr_empty_pages"] == [1]

    def test_an_empty_one_or_a_logo(self, tmp_path, text):
        assert self._empty(_page(tmp_path / "a.pdf", text, ("", 450))) == []
        # On a page with hardly any text even a small picture may be the point.
        assert self._empty(_page(tmp_path / "b.pdf", text, ("Zorro", 120))) == (
            [] if text == LONG else [1])

    def test_one_that_was_read(self, tmp_path, text):
        assert self._empty(_page(tmp_path / "a.pdf", text, ("Zorro", 450)), None) == []


# ── What counts as empty paper ──────────────────────────────────────────

def _scan_of(path, draw):
    from PIL import Image, ImageDraw
    import io
    img = Image.new("L", (1240, 1754), 255)
    draw(img, ImageDraw.Draw(img))
    out = io.BytesIO()
    img.save(out, format="PNG")
    make_image_only_pdf(path, out.getvalue())
    return path


def _small_pale(size, shade):
    from PIL import ImageFont
    return lambda img, d: d.text((300, 900), "Jo Li", fill=shade, font=ImageFont.load_default(size=size))


@pytest.mark.parametrize("size,shade", [(12, 170), (14, 205), (20, 225), (48, 0)])
def test_a_short_pale_name_is_not_empty_paper(tmp_path, size, shade):
    path = _scan_of(tmp_path / "a.pdf", _small_pale(size, shade))
    assert _extract(path, EMPTY_OCR)["ocr_empty_pages"] == [1]


def test_a_pale_name_on_grey_paper(tmp_path):
    def draw(img, d):
        img.paste(200, (0, 0, *img.size))
        _small_pale(16, 170)(img, d)
    assert _extract(_scan_of(tmp_path / "a.pdf", draw), EMPTY_OCR)["ocr_empty_pages"] == [1]


@pytest.mark.parametrize("kind", ["redact", "deidentify"])
def test_specks_on_an_empty_scan_never_fail_the_run(tmp_path, kind):
    import random
    rng = random.Random(1)

    def draw(img, d):
        for _ in range(400):
            img.putpixel((rng.randrange(1240), rng.randrange(1754)), rng.randrange(120, 240))
    path = _scan_of(tmp_path / "a.pdf", draw)
    r = _run(kind, tmp_path, path, _detect(path, EMPTY_OCR))
    assert r.success, r.verification_failures


def test_on_a_page_of_text_the_message_is_about_the_picture(tmp_path):
    path = _page(tmp_path / "a.pdf", LONG, ("Zorro", 450))
    r = _run("deidentify", tmp_path, path, _detect(path, EMPTY_OCR))
    assert r.not_fully_checked and r.unread_pages == [1]
    [warning] = [w for w in r.ocr_warnings if "Not fully checked" in w]
    assert "a picture on page 1 could not be read" in warning


# ── One rule: each region that shows something else was read, or is plain ──

def _png(img):
    import io
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def _words(img, text, at=(60, 100), size=60, fill=0):
    from PIL import ImageDraw, ImageFont
    ImageDraw.Draw(img).text(at, text, fill=fill, font=ImageFont.load_default(size=size))
    return img


def _with(path, add, text=LONG, rotate=0):
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((60, 60), text)
    add(page)
    page.set_rotation(rotate)
    doc.save(str(path))
    doc.close()
    return path


BOX = fitz.Rect(60, 100, 510, 250)


@needs_tesseract
class TestTheOneRule:

    def _flagged(self, path, ocr=EMPTY_OCR):
        return _extract(path, ocr)["ocr_empty_pages"] == [1]

    @pytest.mark.parametrize("text", [LONG, "Jane Citizen"])
    @pytest.mark.parametrize("two_tone", [False, True], ids=["noisy", "two tones"])
    def test_a_noisy_picture_is_not_plain(self, tmp_path, text, two_tone):
        import numpy as np
        from PIL import Image
        rng = np.random.default_rng(1)
        shades = rng.normal(150, 30, (300, 900)) if not two_tone else np.where(
            (np.arange(900) // 90 % 2)[None, :], 90, 200) * np.ones((300, 1))
        img = _words(Image.fromarray(shades.clip(0, 255).astype("uint8")), "Zorro", fill=70)
        path = _with(tmp_path / "a.pdf", lambda p: p.insert_image(BOX, stream=_png(img)), text)
        assert self._flagged(path)

    def _masked(self, path):
        """Stored all black; what shows is the mask: a name."""
        from PIL import Image
        mask = _words(Image.new("L", (900, 300), 0), "Zorro Fenwick", fill=255)
        base = _png(Image.new("RGB", (900, 300), "black"))
        return _with(path, lambda p: p.insert_image(BOX, stream=base, mask=_png(mask)))

    def test_a_picture_whose_words_are_in_its_mask(self, tmp_path):
        path = self._masked(tmp_path / "a.pdf")
        assert self._flagged(path)
        result = _extract(path)
        assert result["ocr_empty_pages"] == []
        assert "Zorro Fenwick" in result["pages"][1]["image_text"]

    @pytest.mark.parametrize("rotate", [0, 90])
    def test_many_small_tiles(self, tmp_path, rotate):
        from PIL import Image
        whole = _words(Image.new("L", (900, 300), 255), "Zorro Fenwick", size=100)

        def tiles(page):
            for x in range(9):
                for y in range(3):
                    page.insert_image(
                        fitz.Rect(60 + 50 * x, 100 + 50 * y, 110 + 50 * x, 150 + 50 * y),
                        stream=_png(whole.crop((100 * x, 100 * y, 100 * x + 100, 100 * y + 100))))
        path = _with(tmp_path / "a.pdf", tiles, rotate=rotate)
        assert self._flagged(path)
        assert "Fenwick" in _extract(path)["pages"][1]["image_text"] or rotate

    @pytest.mark.parametrize("text", [LONG, "Jane Citizen"])
    def test_handwriting_added_as_a_note(self, tmp_path, text):
        path = _with(tmp_path / "a.pdf", lambda p: p.add_ink_annot(
            [[(100, 300), (120, 340), (140, 300), (160, 345), (190, 310)]]), text)
        assert self._flagged(path)

    @pytest.mark.parametrize("text", [LONG, "Jane Citizen"])
    def test_a_highlight_holds_nothing_unread(self, tmp_path, text):
        path = _with(tmp_path / "a.pdf", lambda p: p.add_highlight_annot(fitz.Rect(60, 50, 120, 64)), text)
        assert not self._flagged(path)

    def test_a_drawing_inside_a_highlight(self, tmp_path):
        def add(page):
            page.add_highlight_annot(fitz.Rect(60, 300, 500, 500))
            page.draw_bezier((80, 320), (200, 480), (300, 310), (480, 490))
        assert self._flagged(_with(tmp_path / "a.pdf", add))

    def test_characters_nobody_can_read(self, tmp_path):
        """A font without a letter behind each shape. One such sign is a bullet."""
        path = _with(tmp_path / "a.pdf", lambda p: None)
        real = fitz.Page.get_text
        for odd, flagged in (("\ufffd\ufffd\ufffd", True), ("\ue001\ue002", True), ("\x01\x02", True),
                             ("\uf0b7 item", False)):
            def get_text(page, *a, **k):
                out = real(page, *a, **k)
                return out + odd + "\n" if isinstance(out, str) else out
            with patch.object(fitz.Page, "get_text", get_text):
                assert self._flagged(path) is flagged, ascii(odd)

    @pytest.mark.parametrize("text", [LONG, "Jane Citizen"])
    @pytest.mark.parametrize("dx,dy", [(3, 5), (0, 5), (5, 0)], ids=["slanted", "upright", "level"])
    def test_handwriting_drawn_in_many_short_strokes(self, tmp_path, text, dx, dy):
        def strokes(page):
            for i in range(400):   # each its own drawing
                x, y = 80 + i % 50 * 8, 300 + i // 50 * 10
                page.draw_line((x, y), (x + dx, y + dy), width=0.5)
        assert self._flagged(_with(tmp_path / "a.pdf", strokes, text))

    def test_reading_the_pages_own_words_again_says_nothing_about_the_picture(self, tmp_path):
        """OCR misreads the title; the picture beside it gave nothing."""
        import pytesseract
        from PIL import Image
        scribble = _words(Image.new("L", (900, 300), 255), "~~", size=200)
        path = _with(tmp_path / "a.pdf", lambda p: p.insert_image(BOX, stream=_png(scribble)), "Jane Citizen")
        real = pytesseract.image_to_data

        def ocr(img, **kw):
            answer = real(img, **kw)
            answer["text"] = ["Citizcn" if w == "Citizen" else w if w == "Jane" else ""
                              for w in answer["text"]]
            return answer
        with patch("text_extractor.pytesseract.image_to_data", side_effect=ocr):
            assert TextExtractor().extract_text_from_pdf(path)["ocr_empty_pages"] == [1]

    def test_a_caption_printed_over_a_picture_does_not_answer_for_it(self, tmp_path):
        """Nothing is painted out, so even a plain picture is not plain then."""
        from PIL import Image

        def add(page):
            page.insert_image(BOX, stream=_png(Image.new("L", (900, 300), 240)))
            page.insert_text((100, 180), "Room 5 timetable")
        path = _with(tmp_path / "a.pdf", add)
        assert self._flagged(path) and self._flagged(path, None)

    def test_a_watermark_or_a_paragraph_across_a_picture(self, tmp_path):
        """The box round it covers the picture; the picture is still unread."""
        from PIL import Image
        img = _words(Image.new("L", (900, 300), 255), "Zorro Fenwick")

        def watermark(page):
            page.insert_image(BOX, stream=_png(img))
            page.insert_text((60, 300), "C O N F I D E N T I A L", fontsize=40,
                             morph=(fitz.Point(60, 300), fitz.Matrix(30)), color=(.8, .8, .8))

        def paragraph(page):
            page.insert_image(BOX, stream=_png(img))
            page.insert_text((60, 95), "One line over it\n" + "\n" * 9 + "and one line under it")
        for add in (watermark, paragraph):
            assert self._flagged(_with(tmp_path / "a.pdf", add))

    def test_a_very_low_page_with_a_masked_picture(self, tmp_path):
        """Too low for the old comparison, which then compared nothing."""
        from PIL import Image
        mask = _words(Image.new("L", (900, 45), 0), "Zorro Fenwick", at=(60, 0), size=36, fill=255)
        doc = fitz.open()
        page = doc.new_page(width=300, height=15)
        page.insert_text((2, 5), LONG, fontsize=4)
        page.insert_image(page.rect, stream=_png(Image.new("RGB", (900, 45), "black")), mask=_png(mask))
        doc.save(str(tmp_path / "a.pdf"))
        assert self._flagged(tmp_path / "a.pdf")

    def test_a_searchable_scan_is_read_as_a_picture(self, tmp_path):
        """Its own words are invisible, so they are not painted out."""
        def add(page):
            page.insert_image(page.rect, stream=text_png("Zorro Fenwick"))
            page.insert_text((60, 420), "Zorro Fenwick " + LONG, render_mode=3)
        path = _with(tmp_path / "a.pdf", add)
        assert self._flagged(path) and not self._flagged(path, None)

    def test_an_ordinary_report_with_a_crest_and_a_table_is_not_flagged(self, tmp_path):
        """Bullets, borders, a link, a 5 cm crest."""
        def add(page):
            page.insert_image(fitz.Rect(440, 20, 580, 160), stream=_png(
                _words(__import__("PIL.Image").Image.new("L", (300, 300), 255), "~#~", size=90)))
            for row in range(20):
                for column in range(6):
                    page.draw_rect(fitz.Rect(60 + 80 * column, 200 + 15 * row, 140 + 80 * column, 215 + 15 * row))
                    page.insert_text((64 + 80 * column, 211 + 15 * row), "Term", fontsize=8)
            page.insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(60, 60, 90, 70), "uri": "https://example.com"})
        assert not self._flagged(_with(tmp_path / "a.pdf", add))

    def test_a_box_with_rounded_corners_counts_as_a_drawing(self, tmp_path):
        path = _with(tmp_path / "a.pdf", lambda p: p.draw_rect(fitz.Rect(60, 560, 540, 700), radius=0.1))
        assert self._flagged(path)

    def test_a_picture_is_read_as_stored_and_as_shown(self, tmp_path):
        from PIL import Image
        img = _words(Image.new("L", (900, 300), 255), "Zorro Fenwick")
        path = _with(tmp_path / "a.pdf", lambda p: p.insert_image(BOX, stream=_png(img)))
        import pytesseract
        with patch("text_extractor.pytesseract.image_to_data", side_effect=pytesseract.image_to_data) as ocr:
            result = TextExtractor().extract_text_from_pdf(path)
        assert ocr.call_count == 2 and result["ocr_empty_pages"] == []
        assert result["pages"][1]["image_text"] == "Zorro Fenwick"   # offered once

    def test_text_hidden_under_a_picture_does_not_answer_for_it(self, tmp_path):
        from PIL import Image
        img = _words(Image.new("L", (900, 300), 255), "Zorro Fenwick")

        def add(page):
            page.insert_text((70, 170), "Quite other words lie under here")
            page.insert_image(BOX, stream=_png(img))
        assert self._flagged(_with(tmp_path / "a.pdf", add))

    def test_small_pictures_that_add_up(self, tmp_path):
        from PIL import Image
        img = _png(_words(Image.new("L", (300, 300), 255), "Zorro", size=80))

        def add(count):
            return lambda page: [page.insert_image(
                fitz.Rect(60 + 160 * i, 100, 160 + 160 * i, 200), stream=img) for i in range(count)]
        assert not self._flagged(_with(tmp_path / "a.pdf", add(2)))
        assert self._flagged(_with(tmp_path / "b.pdf", add(3)))

    def test_small_boxes_are_strokes(self, tmp_path):
        def add(page):
            for i in range(400):
                x, y = 80 + i % 50 * 8, 300 + i // 50 * 10
                page.draw_rect(fitz.Rect(x, y, x + 5, y + 3))
        assert self._flagged(_with(tmp_path / "a.pdf", add))

    def test_many_long_lines_each_in_its_own_place(self, tmp_path):
        def add(page):
            for i in range(140):
                page.draw_line((80 + 3 * i, 300 + i % 9), (80 + 3 * i, 370 - i % 7))
        assert self._flagged(_with(tmp_path / "a.pdf", add))

    @pytest.mark.parametrize("text", [LONG, "Jane Citizen"])
    def test_a_table_as_word_draws_it(self, tmp_path, text):
        """Thin boxes for lines, with a dot where they meet."""
        def add(page):
            for row in range(21):
                for column in range(7):
                    x, y = 60 + 70 * column, 200 + 15 * row
                    page.draw_rect(fitz.Rect(x, y, x + .5, y + .5), fill=(0, 0, 0), width=0)
                    if column < 6:
                        page.draw_rect(fitz.Rect(x + .5, y, x + 70, y + .5), fill=(0, 0, 0), width=0)
                    if row < 20:
                        page.draw_rect(fitz.Rect(x, y + .5, x + .5, y + 15), fill=(0, 0, 0), width=0)
        assert not self._flagged(_with(tmp_path / "a.pdf", add, text))

    def test_words_over_a_picture_still_reach_detection(self, tmp_path):
        """The label is the page's own text, the number is in the picture."""
        from PIL import Image
        img = _words(Image.new("L", (900, 300), 255), "123456789", at=(300, 100))

        def add(page):
            page.insert_image(BOX, stream=_png(img))
            page.insert_text((130, 176), "VSN:", fontsize=24)
        result = _extract(_with(tmp_path / "a.pdf", add))
        assert "VSN: 123456789" in result["pages"][1]["image_text"]
        assert result["ocr_empty_pages"] == []

    def test_pictures_side_by_side_each_answer(self, tmp_path):
        """One is read, the one touching it is not."""
        from PIL import Image
        read = _png(_words(Image.new("L", (450, 300), 255), "Zorro", size=90))
        unread = _png(_words(Image.new("L", (450, 300), 255), "~~~", size=90))

        def add(page):
            page.insert_image(fitz.Rect(60, 100, 285, 250), stream=read)
            page.insert_image(fitz.Rect(285, 100, 510, 250), stream=unread)
        assert self._flagged(_with(tmp_path / "a.pdf", add), None)

    def test_tiny_strokes_inside_a_form_box(self, tmp_path):
        """Only the edge of a box is a table's line, not what is written in it."""
        def add(page):
            page.draw_rect(fitz.Rect(60, 280, 540, 460))
            for i in range(600):
                x, y = 80 + i % 60 * 7, 300 + i // 60 * 9
                page.draw_line((x, y), (x + 1.5, y + 1.5), width=0.5)
        assert self._flagged(_with(tmp_path / "a.pdf", add))
