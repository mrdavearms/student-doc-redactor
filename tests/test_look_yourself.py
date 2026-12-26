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
from src.core.redactor import PDFRedactor, RedactionItem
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


def _picture(words, turn=0):
    img = Image.open(io.BytesIO(text_png(words, width=900, height=300, at=(60, 100))))
    out = io.BytesIO()
    img.rotate(turn, expand=True).save(out, format="PNG")
    return out.getvalue()


@needs_tesseract
@pytest.mark.parametrize("mode", MODES)
class TestPictures:

    START = "Look at the pictures on page"

    def test_a_large_picture_with_nothing_found_in_it(self, tmp_path, mode):
        path = _pdf(tmp_path / "a.pdf", lambda p: p.insert_image(
            fitz.Rect(60, 100, 510, 250), stream=_picture("Weekly timetable")))
        r, _, _ = _run(path, mode)
        [warning] = _about(r, self.START)
        assert "page 1:" in warning
        assert r.success and not r.not_fully_checked and "Not fully" not in warning

    def test_a_scanned_page_with_nothing_found_on_it(self, tmp_path, mode):
        make_image_only_pdf(tmp_path / "s.pdf", text_png("Weekly timetable for the class"))
        with fitz.open(str(_pdf(tmp_path / "t.pdf", lambda p: None))) as doc:
            with fitz.open(str(tmp_path / "s.pdf")) as scan:
                doc.insert_pdf(scan)
                doc.insert_pdf(scan)
            doc.save(str(tmp_path / "a.pdf"))
        r, _, _ = _run(tmp_path / "a.pdf", mode)
        [warning] = _about(r, self.START)
        assert "pages 2, 3:" in warning

    def test_a_logo_says_nothing(self, tmp_path, mode):
        path = _pdf(tmp_path / "a.pdf", lambda p: p.insert_image(
            fitz.Rect(400, 20, 460, 40), stream=_picture("School")))
        r, _, _ = _run(path, mode)
        assert not _about(r, self.START)

    def test_an_upside_down_picture_beside_text_is_pointed_to(self, tmp_path, mode):
        path = _pdf(tmp_path / "a.pdf", lambda p: p.insert_image(
            fitz.Rect(60, 100, 510, 250), stream=_picture("Dear Mrs Wilhelmina Fenwick", 180)))
        r, _, _ = _run(path, mode)
        assert len(_about(r, self.START)) == 1

    @pytest.mark.parametrize("stamp", ["", "Page 1", LONG], ids=["bare", "page number", "long footer"])
    @pytest.mark.parametrize("lines", [1, 12], ids=["one line", "a full page"])
    def test_an_upside_down_scan_is_not_fully_checked(self, tmp_path, mode, lines, stamp):
        with fitz.open() as doc:
            page = doc.new_page()
            for i in range(lines):
                page.insert_text((60, 80 + 40 * i), "Zorro Quill is enjoying reading in class.", fontsize=16)
            pix = page.get_pixmap(dpi=200)
            image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).rotate(180)
        out = io.BytesIO()
        image.save(out, format="PNG")
        with fitz.open() as doc:
            page = doc.new_page()
            page.insert_image(page.rect, stream=out.getvalue())
            page.insert_text((60, 820), stamp)
            doc.save(str(tmp_path / "a.pdf"))
        r, _, _ = _run(tmp_path / "a.pdf", mode)
        assert r.not_fully_checked and _about(r, "Not fully checked")


NOTES = {
    "highlight": lambda p: p.add_highlight_annot(fitz.Rect(60, 50, 120, 64)),
    "large highlight": lambda p: p.add_highlight_annot(fitz.Rect(60, 40, 500, 200)),
    "sticky note": lambda p: p.add_text_annot((300, 300), "Ask Priya Raman first"),
    "text box": lambda p: p.add_freetext_annot(fitz.Rect(60, 200, 400, 240), "Ask Priya Raman first"),
}


@pytest.mark.parametrize("mode", MODES)
class TestNotesThatWereRead:

    @pytest.mark.parametrize("kind", NOTES)
    def test_not_called_unchecked(self, tmp_path, mode, kind):
        r, pii, _ = _run(_pdf(tmp_path / "a.pdf", NOTES[kind]), mode)
        assert r.success and not r.not_fully_checked
        assert "highlight" in kind or any("Raman" in m.text for m in pii.matches)

    def test_the_writer_of_a_note_is_read_too(self, tmp_path, mode):
        def add(page):
            note = page.add_highlight_annot(fitz.Rect(60, 50, 120, 64))
            note.set_info(title="Quill, Zorro", content="Zorro did well")
            note.update()
        line = "The class is enjoying reading very much this term."
        r, pii, _ = _run(_pdf(tmp_path / "a.pdf", add, (line,)), mode)
        assert {"Zorro", "Quill"} <= {m.text for m in pii.matches}
        assert r.success and not r.not_fully_checked
        if mode == "redact":
            with fitz.open(str(r.output_path)) as doc:
                assert not list(doc[0].annots())

    @pytest.mark.parametrize("add", [
        lambda p: p.add_ink_annot([[(100, 300), (120, 340), (140, 300)]]),
        lambda p: p.add_stamp_annot(fitz.Rect(60, 200, 200, 240)),
    ], ids=["ink", "stamp"])
    def test_anything_else_added_still_is(self, tmp_path, mode, add):
        r, _, _ = _run(_pdf(tmp_path / "a.pdf", add), mode)
        assert r.not_fully_checked


@needs_tesseract
def test_a_note_is_no_sign_that_a_picture_was_cleaned(tmp_path):
    """Detection read "Fenwick" in the picture, removal did not: say so, note or no note."""
    def add(page):
        page.insert_image(fitz.Rect(60, 100, 510, 250), stream=_picture("Weekly timetable"))
        page.add_text_annot((300, 300), "Ask Fenwickson first, or Fenwick")
    path = _pdf(tmp_path / "a.pdf", add)
    redactor = PDFRedactor()
    ok, _ = redactor.redact_pdf(path, tmp_path / "out.pdf", [RedactionItem(1, "Fenwick")])
    assert ok and redactor.unmatched_texts == ["Fenwick"]
    with fitz.open(str(tmp_path / "out.pdf")) as doc:
        assert not list(doc[0].annots())


@pytest.mark.parametrize("note, found", [("Ask Fenwick first", True), ("Ask Fenwickson first", False)])
def test_a_name_only_a_note_holds_is_found_there(tmp_path, note, found):
    path = _pdf(tmp_path / "a.pdf", lambda p: p.add_text_annot((300, 300), note))
    redactor = PDFRedactor()
    ok, _ = redactor.redact_pdf(path, tmp_path / "out.pdf", [RedactionItem(1, "Fenwick")])
    assert ok and redactor.unmatched_texts == ([] if found else ["Fenwick"])
