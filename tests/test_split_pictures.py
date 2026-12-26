"""
A scan stored in strips can have a name cut across two of them. Neither strip
shows it, so detection has to read them together, and what it then offers must
be removed, or the file set aside.
"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

import fitz
import pytest
from PIL import Image

from test_short_text_pages import LONG, _detect, _png, _read, _run, _words, needs_tesseract

pytestmark = needs_tesseract


def _strips(path, upright=False):
    """A picture saying "Zorro Quillfeather", cut through the letters."""
    whole = _words(Image.new("L", (900, 300), 255), "Seen by Zorro Quillfeather", at=(60, 100), size=60)
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((60, 60), LONG)
    if upright:
        page.insert_image(fitz.Rect(60, 100, 290, 250), stream=_png(whole.crop((0, 0, 460, 300))))
        page.insert_image(fitz.Rect(290, 100, 510, 250), stream=_png(whole.crop((460, 0, 900, 300))))
    else:
        page.insert_image(fitz.Rect(60, 100, 510, 166), stream=_png(whole.crop((0, 0, 900, 132))))
        page.insert_image(fitz.Rect(60, 166, 510, 250), stream=_png(whole.crop((0, 132, 900, 300))))
    doc.save(str(path))
    doc.close()
    return path


@pytest.mark.parametrize("upright", [False, True], ids=["one above the other", "side by side"])
def test_detection_reads_them_together(tmp_path, upright):
    pii = _detect(_strips(tmp_path / "a.pdf", upright))
    assert "Zorro Quillfeather" in pii.text_data["pages"][1]["image_text"]
    assert any("Quillfeather" in m.text for m in pii.matches)


@pytest.mark.parametrize("kind", ["redact", "deidentify"])
@pytest.mark.parametrize("upright", [False, True], ids=["one above the other", "side by side"])
def test_the_name_goes(tmp_path, kind, upright):
    path = _strips(tmp_path / "a.pdf", upright)
    r = _run(kind, tmp_path, path, _detect(path))
    assert r.success, r.verification_failures
    text = _read(r.output_path)
    if kind == "redact":
        import pytesseract
        from redactor import render_page
        with fitz.open(str(r.output_path)) as doc:
            text += pytesseract.image_to_string(render_page(doc[0], 300))
    assert "Quillfeather" not in text and "reading program" in text


def test_on_a_turned_page(tmp_path):
    """Boxes are laid where the page shows the name. Strips upside down for
    the page's own direction, so that turned they read the right way up."""
    from redactor import PDFRedactor, RedactionItem, render_page
    import pytesseract
    whole = _words(Image.new("L", (900, 300), 255), "Seen by Zorro Quillfeather", at=(60, 100), size=60)
    turned = whole.rotate(180)
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((60, 700), LONG)
    page.insert_image(fitz.Rect(60, 100, 510, 184), stream=_png(turned.crop((0, 0, 900, 168))))
    page.insert_image(fitz.Rect(60, 184, 510, 250), stream=_png(turned.crop((0, 168, 900, 300))))
    page.set_rotation(180)
    src, out = tmp_path / "a.pdf", tmp_path / "out.pdf"
    doc.save(str(src))
    ok, message = PDFRedactor().redact_pdf(src, out, [RedactionItem(1, "Zorro Quillfeather")])
    assert ok, message
    with fitz.open(str(out)) as done:
        text = pytesseract.image_to_string(render_page(done[0], 300))
        assert LONG in done[0].get_text()
    assert "Seen by" in text and "Quill" not in text and "feather" not in text


@pytest.mark.parametrize("same_place", [False, True])
def test_a_picture_under_another_still_answers_for_itself(tmp_path, same_place):
    """The joined area is then the lower picture's own rectangle."""
    from unittest.mock import patch
    from text_extractor import TextExtractor
    import pytesseract
    big = fitz.Rect(60, 100, 510, 400)
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((60, 60), LONG)
    page.insert_image(big, stream=_png(_words(Image.new("L", (900, 600), 255), "~~ ~~", at=(100, 400), size=150)))
    page.insert_image(big if same_place else fitz.Rect(100, 120, 400, 220), keep_proportion=False,
                      stream=_png(_words(Image.new("L", (900, 300), 255), "Zorro", size=120)))
    path = tmp_path / "a.pdf"
    doc.save(str(path))
    doc.close()
    real, big_ones = pytesseract.image_to_data, []

    def ocr(img, **kw):
        """Finds nothing in any picture the size of the large one."""
        answer = real(img, **kw)
        if img.height > 1000:
            big_ones.append(1)
            answer["text"] = [""] * len(answer["text"])
        return answer
    with patch("text_extractor.pytesseract.image_to_data", side_effect=ocr):
        assert TextExtractor().extract_text_from_pdf(path)["ocr_empty_pages"] == [1]
    assert big_ones


def test_a_joined_area_that_cannot_be_read_is_reported(tmp_path):
    """Both strips are read; reading them together fails."""
    from unittest.mock import patch
    from text_extractor import TextExtractor
    import pytesseract
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((60, 60), LONG)
    for i, word in enumerate(("Zorro", "Fenwick")):
        page.insert_image(fitz.Rect(60, 100 + 100 * i, 510, 200 + 100 * i), stream=_png(
            _words(Image.new("L", (900, 200), 255), word, at=(60, 50), size=90)))
    path = tmp_path / "a.pdf"
    doc.save(str(path))
    doc.close()
    real = pytesseract.image_to_data

    def ocr(img, **kw):
        if img.height > 700:
            raise RuntimeError("Tesseract process timeout")
        return real(img, **kw)
    assert TextExtractor().extract_text_from_pdf(path)["ocr_empty_pages"] == []
    with patch("text_extractor.pytesseract.image_to_data", side_effect=ocr):
        assert TextExtractor().extract_text_from_pdf(path)["ocr_empty_pages"] == [1]


@pytest.mark.parametrize("texts", [["Zorro", "Zorro Quillfeather"], ["Zorro Quillfeather", "Zorro"]])
def test_part_of_the_name_in_one_strip_does_not_save_the_rest(tmp_path, texts):
    """"Zorro" is whole in the first strip, the surname is cut by the join."""
    from redactor import PDFRedactor, RedactionItem, render_page
    import pytesseract
    path, out = _strips(tmp_path / "a.pdf", upright=True), tmp_path / "out.pdf"
    ok, message = PDFRedactor().redact_pdf(path, out, [RedactionItem(1, t) for t in texts])
    assert ok, message
    with fitz.open(str(out)) as done:
        text = pytesseract.image_to_string(render_page(done[0], 300))
    assert "Seen by" in text
    assert not [part for part in ("Zor", "orro", "Quil", "uill", "feat", "ther") if part in text], text


# ── A page read whole by OCR, and what counts as removed ────────────────

def _scan(path, rotation=0):
    """No text layer: "Zorro" can be read as it is, the surname sits in two
    strips."""
    whole = _words(Image.new("L", (900, 300), 255), "Seen by Zorro Quillfeather", at=(60, 100), size=60)
    whole = whole.rotate(rotation, expand=True)   # so that turned it reads upright
    w, h = whole.size
    doc = fitz.open()
    page = doc.new_page()
    half = w // 2
    page.insert_image(fitz.Rect(60, 100, 60 + half / 2, 100 + h / 2), stream=_png(whole.crop((0, 0, half, h))))
    page.insert_image(fitz.Rect(60 + half / 2, 100, 60 + w / 2, 100 + h / 2),
                      stream=_png(whole.crop((half, 0, w, h))))
    page.set_rotation(rotation)
    doc.save(str(path))
    doc.close()
    return path


def _blind_to(word, monkeypatch):
    """The reading of a whole page misses `word`; that of the joined area does not."""
    import redactor
    real = redactor._ocr_words

    def ocr(img, *rest, **kw):
        words = real(img, *rest, **kw)
        return [w for w in words if word not in w[0]] if min(img.size) > 2000 else words
    monkeypatch.setattr(redactor, "_ocr_words", ocr)


def _redact(path, out, texts):
    from redactor import PDFRedactor, RedactionItem
    r = PDFRedactor()
    ok, message = r.redact_pdf(path, out, [RedactionItem(1, t) for t in texts])
    assert ok, message
    return r


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_boxes_are_laid_on_a_page_replaced_by_its_picture(tmp_path, monkeypatch, rotation):
    import pytesseract
    from redactor import render_page
    _blind_to("Quill", monkeypatch)
    out = tmp_path / "out.pdf"
    r = _redact(_scan(tmp_path / "a.pdf", rotation), out, ["Zorro", "Quillfeather"])
    assert r.unmatched_texts == []
    with fitz.open(str(out)) as done:
        text = pytesseract.image_to_string(render_page(done[0], 300))
    assert "Seen by" in text and "Zorro" not in text
    assert not [part for part in ("Quil", "uill", "feat", "ther") if part in text], text


@pytest.mark.parametrize("scan", [True, False])
def test_nothing_drawn_means_not_removed(tmp_path, monkeypatch, scan):
    from redactor import PDFRedactor
    _blind_to("Quill", monkeypatch)
    monkeypatch.setattr(PDFRedactor, "_apply_redactions", staticmethod(lambda page, **kw: None))
    # "Zorro" is found by reading the whole scanned page, and covered on it.
    path = _scan(tmp_path / "a.pdf") if scan else _strips(tmp_path / "a.pdf")
    texts = ["Zorro", "Quillfeather"] if scan else ["Quillfeather"]
    assert _redact(path, tmp_path / "out.pdf", texts).unmatched_texts == ["Quillfeather"]


def test_nor_for_the_text_of_a_page(tmp_path, monkeypatch):
    from redactor import PDFRedactor
    doc = fitz.open()
    doc.new_page().insert_text((60, 60), "Seen by Zorro Quillfeather, VSN 123 456 789")
    doc.save(str(tmp_path / "a.pdf"))
    texts = ["Zorro", "Quillfeather", "123456789"]
    assert _redact(tmp_path / "a.pdf", tmp_path / "out.pdf", texts).unmatched_texts == []
    monkeypatch.setattr(PDFRedactor, "_apply_redactions", staticmethod(lambda page, **kw: None))
    assert _redact(tmp_path / "a.pdf", tmp_path / "out.pdf", texts).unmatched_texts == texts


def test_nor_for_a_picture_that_could_not_be_put_back(tmp_path, monkeypatch):
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((60, 60), LONG)
    page.insert_image(fitz.Rect(60, 100, 510, 250), stream=_png(
        _words(Image.new("L", (900, 300), 255), "Quillfeather", at=(60, 100), size=60)))
    doc.save(str(tmp_path / "a.pdf"))
    assert _redact(tmp_path / "a.pdf", tmp_path / "out.pdf", ["Quillfeather"]).unmatched_texts == []

    def broken(*a, **kw):
        raise RuntimeError("no")
    monkeypatch.setattr(fitz.Page, "replace_image", broken)
    assert _redact(tmp_path / "a.pdf", tmp_path / "out2.pdf",
                   ["Quillfeather"]).unmatched_texts == ["Quillfeather"]
