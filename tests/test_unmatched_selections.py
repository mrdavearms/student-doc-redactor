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


def _run(path, texts, ocr_pages=(), source="regex", everywhere=False, page=1, **kw):
    """An item is a text, on `page`, or a (text, page) pair."""
    matches = [PIIMatch(text=t, category="Student name", confidence=0.95, page_num=n,
                        line_num=1, context="", source=source, added_everywhere=everywhere)
               for t, n in (i if isinstance(i, tuple) else (i, page) for i in texts)]
    results = RedactionService().execute(RedactionRequest(
        folder_path=path.parent, student_name="Nobody Here", documents=[path],
        detected_pii={path: {"matches": matches, "text_data": {
            "ocr_pages": list(ocr_pages), "unread_pages": list(kw.pop("unread_pages", ()))}}},
        user_selections={f"{path}_{i}": True for i in range(len(matches))}, **kw))
    return results, results.document_results[0]


def _scan(path, text="Report for Zorro today."):
    make_image_only_pdf(path, text_png(text))
    return path


@needs_tesseract
def test_half_a_double_name_on_a_scan(tmp_path):
    _, r = _run(_scan(tmp_path / "a.pdf", "Report for Anna Smith-Jones today."),
                ["Anna Smith-Jones", "Smith-Jones", "Smith", "Jones"], ocr_pages=[1])
    assert r.success and r.unmatched_selections == 0 and not r.not_fully_checked


def _found_in(words, items):
    from PIL import Image, ImageDraw
    from redactor import PDFRedactor, RedactionItem
    redactor = PDFRedactor()
    boxes = [(w, (100 * i, 0, 100 * i + 80, 20)) for i, w in enumerate(words)]
    redactor._match_and_redact_ocr_words(
        ImageDraw.Draw(Image.new("RGB", (600, 40))), boxes, [RedactionItem(1, t) for t in items])
    return set(redactor._found)


@pytest.mark.parametrize("words, items, found", [
    # Read exactly, inside the word another item covers.
    (["Anna", "Smith-Jones"], ["Anna Smith-Jones", "Smith", "Jones"], {"Anna Smith-Jones", "Smith", "Jones"}),
    # Another selected name, one letter away, is not this one.
    (["Smith"], ["Smith", "Smyth"], {"Smith"}),
    (["Smith-Jones"], ["Smith-Jones", "Smyth"], {"Smith-Jones"}),
    (["Anna", "Smith"], ["Anna Smith", "Anna Smyth"], {"Anna Smith"}),
    (["Anna", "Smith"], ["Anna Smith", "Smyth"], {"Anna Smith"}),
    (["Johnston's"], ["Johnston", "Johnstone"], {"Johnston"}),
    (["Johnston\u2019s,"], ["Johnstone", "Johnston"], {"Johnston"}),
    (["joann@x.com"], ["joann@x.com", "ann@x.com"], {"joann@x.com"}),
    # A misread name on its own still counts.
    (["Smyth", "left"], ["Smith"], {"Smith"}),
    # Never put together from different places.
    (["Quill", "met", "Zorro"], ["Zorro", "Quill", "Zorro Quill"], {"Zorro", "Quill"}),
    (["Quill-Zorro"], ["Quill-Zorro", "Zorro Quill"], {"Quill-Zorro"}),
    (["young-Quill"], ["Quill", "Young"], {"Quill"}),
])
def test_what_counts_as_found_in_a_picture(words, items, found):
    assert _found_in(words, items) == found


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

    def test_an_item_typed_in_for_this_document(self, tmp_path):
        """The teacher says it is here, so finding it nowhere is worth saying."""
        _, r = _run(_pdf(tmp_path / "a.pdf", [(300, "Report for Zorro today.")]),
                    ["Wilhelmina"], source="manual")
        assert r.unmatched_selections == 1 and r.not_fully_checked

    def test_an_item_added_to_every_document(self, tmp_path):
        """Nobody said it was in this one, and its text can be read in full."""
        _, r = _run(_pdf(tmp_path / "a.pdf", [(300, "Report for Zorro today.")]),
                    ["Wilhelmina"], source="manual", everywhere=True)
        assert r.unmatched_selections == 0 and not r.not_fully_checked

    @pytest.mark.parametrize("make,ocr_pages,unread", [
        (lambda p: _pages(p, ["Zorro came."], "scan"), [2], []),
        (lambda p: _pages(p, ["Zorro came.", "Page two."]), [], [2]),
        (lambda p: _pdf(p, [(300, "A picture.")], lambda page: page.insert_image(
            fitz.Rect(60, 320, 400, 420), stream=text_png("plain", width=700, height=200,
                                                          at=(60, 60)))), [], []),
    ], ids=["a scanned page", "an unread page", "a picture"])
    def test_but_it_counts_where_something_had_to_be_read(self, tmp_path, make, ocr_pages, unread):
        """Whatever page number came with it: that one is only a stand-in."""
        path = make(tmp_path / "a.pdf") or tmp_path / "a.pdf"
        _, r = _run(path, ["Wilhelmina"], source="manual", everywhere=True,
                    ocr_pages=ocr_pages, unread_pages=unread)
        assert r.unmatched_selections == 1 and r.not_fully_checked

    def test_a_match_on_one_page_does_not_hide_a_miss_on_another(self, tmp_path):
        path = _pages(tmp_path / "a.pdf", ["Report for Zorro.", "Nobody is named here."])
        _, r = _run(path, [("Zorro", 1), ("Zorro", 2)])
        assert r.success and r.unmatched_selections == 1 and r.not_fully_checked

    def test_the_same_with_a_scan(self, tmp_path):
        path = _pages(tmp_path / "a.pdf", ["Report for Zorro."], "scan")
        _, r = _run(path, [("Zorro", 1), ("Zorro", 2)], ocr_pages=[2])
        assert r.unmatched_selections == 1


def _pages(path, lines, last=None):
    """A page for each line, and a scanned page about nobody after them."""
    doc = fitz.open()
    for line in lines:
        doc.new_page().insert_text((60, 300), line, fontsize=12)
    if last:
        page = doc.new_page()
        page.insert_image(page.rect, stream=text_png("A page about nobody."))
    doc.save(str(path))
    doc.close()
    return path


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


@needs_tesseract
@pytest.mark.parametrize("zones", [False, True])
def test_one_name_on_three_pages_all_found(tmp_path, zones):
    """In the text, in a form field and in a picture: nothing to warn about."""
    path = tmp_path / "a.pdf"
    doc = fitz.open()
    doc.new_page().insert_text((60, 300), "Report for Zorro Fenwick.")
    _field(doc.new_page())
    page = doc.new_page()
    page.insert_image(page.rect, stream=text_png("Zorro Fenwick"))
    doc.save(str(path))
    doc.close()
    _, r = _run(path, [("Zorro Fenwick", 1), ("Zorro Fenwick", 2), ("Zorro Fenwick", 3),
                       ("Zorro", 3)], ocr_pages=[3], redact_header_footer=zones)
    assert r.success, r.verification_failures
    assert r.unmatched_selections == 0 and not r.not_fully_checked


@needs_tesseract
def test_one_picture_used_on_two_pages(tmp_path):
    """It is stored once and changed once, and gone from both."""
    path = tmp_path / "a.pdf"
    doc = fitz.open()
    xref = 0
    for line in ("Page one.", "Page two."):
        page = doc.new_page()
        page.insert_text((60, 300), line)
        xref = page.insert_image(fitz.Rect(60, 320, 400, 420), xref=xref, stream=None if xref else
                                 text_png("Zorro Fenwick", width=700, height=200, at=(60, 60)))
    doc.save(str(path))
    doc.close()
    _, r = _run(path, [("Zorro Fenwick", 1), ("Zorro Fenwick", 2)])
    assert r.success, r.verification_failures
    assert r.unmatched_selections == 0


def test_the_every_document_mark_is_kept(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from backend import main
    doc = str(_pdf(tmp_path / "a.pdf", [(300, "Nothing here.")]))
    monkeypatch.setitem(main._detection_cache, doc, {
        "matches": [], "text_data": {"pages": {}, "ocr_pages": []}})
    client = TestClient(main.app)
    for extra in ({}, {"added_everywhere": True}):
        assert client.post("/api/pii/manual", json={
            "doc_path": doc, "text": "Wilhelmina", "page_num": 1, **extra}).status_code == 200
    assert [m.added_everywhere for m in main._detection_cache[doc]["matches"]] == [False, True]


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


@needs_tesseract
def test_typed_for_this_document_after_being_added_to_every_one(tmp_path, monkeypatch):
    """The teacher now says it IS here. The item stays where it is in the list
    (rule 31) and there is still one of it."""
    from fastapi.testclient import TestClient
    from backend import main
    doc = str(_pdf(tmp_path / "b.pdf", [(300, "Nothing here.")]))
    monkeypatch.setitem(main._detection_cache, doc, {
        "matches": [PIIMatch(text="Zorro", category="Manual", confidence=1.0, page_num=1,
                             line_num=0, context="", source="manual")],
        "text_data": {"pages": {}, "ocr_pages": []}})
    client = TestClient(main.app)

    def add(text, **extra):
        return client.post("/api/pii/manual", json={
            "doc_path": doc, "text": text, "page_num": 1, **extra}).json()

    def run():
        return client.post("/api/redact", json={
            "folder_path": str(tmp_path), "student_name": "Nobody Here", "documents": [doc],
            "detected_pii": {}, "selected_keys": [f"{doc}_1"], "folder_action": "overwrite",
        }).json()["document_results"][0]

    first = add("Wilhelmina", added_everywhere=True)
    assert first["index"] == 1 and first["match"]["added_everywhere"] is True
    assert run()["not_fully_checked"] is False
    # Another spelling can be another item (rule 7a), so it gets its own.
    assert add("wilhelmina")["index"] == 2
    main._detection_cache[doc]["matches"].pop()
    second = add("Wilhelmina")
    assert second["index"] == 1 and second["match"]["added_everywhere"] is False
    assert [m.text for m in main._detection_cache[doc]["matches"]] == ["Zorro", "Wilhelmina"]
    result = run()
    assert result["not_fully_checked"] is True and result["unmatched_selections"] == 1
