"""
A name a person still reads although the page does not hold it as one plain
word: cut by a hyphen at a line end, with a digit joined to it, or with its
letters spaced out. Detection, both pathways and both checks must agree. All
names are invented.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

from types import SimpleNamespace

import fitz
import pytest

from case_rules import case_allows
from pii_detector import PIIDetector
from redactor import PDFRedactor, RedactionItem, _pii_visible_in_text
from src.core.pseudonym_map import PseudonymMap
from src.core.text_deidentifier import deidentify_text, verify_deidentified

# (text, student's full name, the variation that is found, what must be gone)
HELD = [
    ("Read by Zorro Quill-\nfeather is going.", "Zorro Quillfeather", "Quillfeather", ("Quill", "feather")),
    ("Read by Quill\u2010\n  feather today.", "Zorro Quillfeather", "Quillfeather", ("Quill", "feather")),
    ("Her carer is Patri-\ncia here.", "Patricia Quill", "Patricia", ("Patri", "cia")),
    ("Written for Quill2 today.", "Zorro Quill", "Quill", ("Quill",)),
    ("Login Quill7B today.", "Zorro Quill", "Quill", ("Quill",)),
    ("Login 7quill today.", "Zorro Quill", "Quill", ("quill",)),
    ("Login zorroquill7 today.", "Zorro Quill", "Zorro Quill", ("zorro", "quill")),
    ("Login Young7 today.", "Zorro Young", "Young", ("Young",)),
    ("Plan for Z o r r o  Q u i l l today.", "Zorro Quill", "Zorro Quill", ("Z o r", "Q u i")),
    ("Plan for Q U I L L today.", "Zorro Quill", "Quill", ("Q U I",)),
]
# (text, student's full name, the variation that must not be found in it)
NOT_HELD = [
    ("They are under-\nstanding more.", "Zorro Derst", "Derst"),
    ("Read the an-\nnual report.", "Ann Quill", "Ann"),
    ("Login Li7 and 7Li today.", "Mei Li", "Li"),
    ("Login young7 today.", "Zorro Young", "Young"),
    ("Some y o u n g people.", "Zorro Young", "Young"),
    ("Two you-\nng people.", "Zorro Young", "Young"),
    ("Quills7 and aquill7 today.", "Zorro Quill", "Quill"),
    ("Options a n n u a l here.", "Ann Quill", "Ann"),
]


def _found(text, student):
    return {m.text.lower() for m in PIIDetector(student).detect_pii_in_text(text, 1)
            if m.category == "Student name" and case_allows(m.text, m.text)}


def _replaced(text, student, name):
    return deidentify_text(text, [SimpleNamespace(text=name, category="Student name")],
                           PseudonymMap(student))[0]


def _redacted(tmp_path, text, name):
    doc = fitz.open()
    page = doc.new_page()
    for i, line in enumerate(text.split("\n")):
        page.insert_text((60, 90 + 20 * i), line.replace("\u2010", "-"), fontsize=11)
    doc.save(str(tmp_path / "in.pdf"))
    out = tmp_path / "out.pdf"
    redactor = PDFRedactor()
    ok, message = redactor.redact_pdf(tmp_path / "in.pdf", out, [RedactionItem(1, name)])
    assert ok, message
    with fitz.open(str(out)) as doc:
        return doc[0].get_text(), redactor, out


@pytest.mark.parametrize("text, student, name, gone", HELD)
def test_detection_offers_it(text, student, name, gone):
    assert name.lower() in _found(text, student)


@pytest.mark.parametrize("text, student, name, gone", HELD)
def test_both_checks_see_it(text, student, name, gone):
    assert _pii_visible_in_text(name, text)
    assert _pii_visible_in_text(name, " ".join(text.split()))   # as re-flowed prose
    assert verify_deidentified(text, [name]) == [name]


@pytest.mark.parametrize("text, student, name, gone", HELD)
def test_it_is_replaced(text, student, name, gone):
    out = _replaced(text, student, name)
    assert "[Student]" in out
    assert not [piece for piece in gone if piece in out]
    assert verify_deidentified(out, [name], ["[Student]"]) == []


@pytest.mark.parametrize("text, student, name, gone", HELD)
def test_it_is_blacked_out(tmp_path, text, student, name, gone):
    left, redactor, out = _redacted(tmp_path, text, name)
    assert not [piece for piece in gone if piece in left]
    assert "today" in left or "going" in left or "here" in left
    assert redactor.verify_text_layer(out, [name])[0]
    assert redactor.unmatched_texts == []


@pytest.mark.parametrize("text, student, name", NOT_HELD)
def test_anything_else_is_left_alone(tmp_path, text, student, name):
    assert name.lower() not in _found(text, student)
    assert not _pii_visible_in_text(name, text)
    assert _replaced(text, student, name) == text
    assert verify_deidentified(text, [name]) == []
    left, _, _ = _redacted(tmp_path, text, name)
    assert left.split() == text.split()


@pytest.mark.parametrize("text", [text for text, *_ in HELD if "\u2010" not in text])
def test_the_whole_way_in_a_picture(text):
    """OCR gives words without line ends; the same matching has to cover them."""
    from PIL import Image, ImageDraw
    student, name = next((s, n) for t, s, n, _ in HELD if t == text)
    words, y = [], 0
    for line in text.split("\n"):
        x = 0
        for word in line.split():
            words.append((word, (x, y, x + 10 * len(word), y + 10)))
            x += 10 * len(word) + 10
        y += 30
    redactor = PDFRedactor()
    img = Image.new("RGB", (800, 100), "white")
    assert redactor._match_and_redact_ocr_words(
        ImageDraw.Draw(img), words, [RedactionItem(1, name)], padding=0)
    left = " ".join(w for w, (x0, y0, x1, y1) in words if img.getpixel((x0 + 5, y0 + 5)) != (0, 0, 0))
    assert not _pii_visible_in_text(name, left)
    assert redactor._found == [name]


@pytest.mark.parametrize("held", ["Quill7B", "Q u i l l", "Quill-\nfeather's plan", "7quill"])
@pytest.mark.parametrize("where", ["bookmark", "note", "author", "subject"])
def test_bookmarks_and_notes(tmp_path, held, where):
    name = "Quillfeather" if "feather" in held else "Quill"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((60, 90), "Reading is steady.", fontsize=11)
    if where == "bookmark":
        doc.set_toc([[1, f"Plan {held.replace(chr(10), ' ')} here", 1]])
    else:
        note = page.add_text_annot((300, 300), "A note" if where != "note" else held)
        note.set_info(**{"note": {}, "author": {"title": held}, "subject": {"subject": held}}[where])
        note.update()
    doc.save(str(tmp_path / "in.pdf"))
    redactor = PDFRedactor()
    clean, failures = redactor.verify_text_layer(tmp_path / "in.pdf", [name])
    assert not clean and failures
    out = tmp_path / "out.pdf"
    assert redactor.redact_pdf(tmp_path / "in.pdf", out, [RedactionItem(1, name)])[0]
    assert redactor.verify_text_layer(out, [name]) == (True, [])
    with fitz.open(str(out)) as doc:
        if where == "bookmark":
            title = doc.get_toc()[0][1]
            assert "[REDACTED]" in title and "uill" not in title and "feather" not in title
        else:
            assert not list(doc[0].annots())


@pytest.mark.parametrize("text, found", [
    ("Seen at Wattle Grove Cli-\nnic today.", {"wattle grove clinic", "wattle", "grove"}),
    ("Seen at Wat-\ntle today.", {"wattle"}),
    ("Login Wattle7 today.", {"wattle"}),
    ("Login wattlegroveclinic7 today.", {"wattle grove clinic"}),
    ("The Wattles are out.", set()),
])
def test_organisations_are_found_the_same_way(text, found):
    detector = PIIDetector("Zorro Quill", organisation_names=["Wattle Grove Clinic"])
    assert {m.text.lower() for m in detector.detect_pii_in_text(text, 1)
            if m.category == "Organisation name"} == found
