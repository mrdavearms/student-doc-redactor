"""
One number, however it is spaced.

"VSN: 123456789" was ticked and "Office copy 123 456 789" stayed readable, with
the run reported as a success: every stage looked for the digits only as they
were written the first time.
"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

import re
from types import SimpleNamespace

import fitz
import pytest

from redactor import PDFRedactor, RedactionItem, _pii_visible_in_text, match_key
from security_fixtures import make_image_only_pdf
from src.core.pseudonym_map import PseudonymMap
from src.core.text_deidentifier import deidentify_text, verify_deidentified
from test_short_text_pages import _detect, _read, _run, needs_tesseract

FORMS = {
    "123456789": ["123 456 789", "123-456-789", "123 456789", "1234 56789", "123\u2013456\u2013789",
                  "123.456.789", "123\u00a0456\u00a0789", "123  456  789"],
    "0412 345 678": ["0412345678", "0412-345-678", "04 1234 5678", "0412.345.678"],
    "(02) 1234 5678": ["0212345678", "02 1234 5678", "02-1234-5678"],
    "+61 412 345 678": ["+61412345678", "+61-412-345-678", "61 412 345 678"],
    "2123 45670 1": ["2123456701", "2123-45670-1"],
    "123 456 789A": ["123456789A", "123-456-789A", "123 456 789 A"],
    "12 345 678 901": ["12345678901", "12-345-678-901"],
    "PA1234567": ["PA 1234567", "PA-1234567"],
    "CIT1234": ["CIT 1234", "CIT-1234"],
}
PAIRS = [(a, b) for first, others in FORMS.items() for o in others for a, b in ((first, o), (o, first))]
# Selected, and a text it is only part of.
LONGER = [("123456789", t) for t in (
    "1234567890", "0123456789", "123 456 7890", "0123 456 789", "123-456-789-0", "0-123-456-789",
    "123.456.789.0", "A123456789", "123456788", "123 456 788", "12345678")]


def _digits(text):
    return re.sub(r"\W", "", text)


class TestEveryStageAgrees:

    @pytest.mark.parametrize("selected,written", PAIRS)
    def test_it_is_seen_and_replaced(self, selected, written):
        text = f"Office copy {written}, today."
        assert _pii_visible_in_text(selected, text)
        assert verify_deidentified(text, [selected]) == [selected]
        chosen = [SimpleNamespace(text=selected, category="Student number")]
        out, count = deidentify_text(text, chosen, PseudonymMap("Jane Citizen"))
        assert count == 1 and _digits(written) not in _digits(out)
        assert out.startswith("Office copy [") and out.endswith("], today.")

    @pytest.mark.parametrize("selected,text", LONGER)
    def test_not_inside_another_number(self, selected, text):
        assert not _pii_visible_in_text(selected, f"Ref {text} only")
        chosen = [SimpleNamespace(text=selected, category="Student number")]
        assert deidentify_text(f"Ref {text} only", chosen, PseudonymMap("Jane Citizen"))[1] == 0

    def test_exactly_as_written_always_counts(self):
        """A Medicare card with its line number, for one."""
        assert _pii_visible_in_text("2123 45670 1", "Medicare 2123 45670 1-2")

    def test_one_key(self):
        assert match_key("123 456 789") == match_key("123-456-789") == match_key("123456789")
        assert match_key("12/03/2015") != match_key("12032015")

    def test_a_date_and_an_address_are_not_such_numbers(self):
        assert not _pii_visible_in_text("12/03/2015", "ref 12032015")
        assert match_key("3 Kew St 3101") != match_key("3KewSt3101")


def _pdf(path, lines, scan=False):
    doc = fitz.open()
    page = doc.new_page()
    for i, line in enumerate(lines):
        page.insert_text((60, 100 + 30 * i), line, fontsize=14)
    if scan:
        make_image_only_pdf(path, page.get_pixmap(dpi=200).tobytes("png"))
    else:
        doc.save(str(path))
    doc.close()
    return path


@needs_tesseract
@pytest.mark.parametrize("scan", [False, True], ids=["text", "scan"])
@pytest.mark.parametrize("kind", ["redact", "deidentify"])
@pytest.mark.parametrize("first,second", [
    ("123456789", "123 456 789"), ("123 456 789", "123456789"), ("123 456 789", "123-456-789")])
def test_both_ways_of_writing_it_go(tmp_path, kind, first, second, scan):
    path = _pdf(tmp_path / "report.pdf", [
        "Support report for Jane Citizen", f"VSN: {first}", f"Office copy {second}",
        "Invoice 1234567890 was paid in term three."], scan)
    pii = _detect(path)
    r = _run(kind, tmp_path, path, pii)
    assert r.success, r.verification_failures
    assert not r.not_fully_checked
    text = _read(r.output_path)
    if scan and kind == "redact":
        import pytesseract
        from redactor import render_page
        with fitz.open(str(r.output_path)) as doc:
            text = pytesseract.image_to_string(render_page(doc[0], 300))
    assert "Office copy" in text and "1234567890" in text
    assert "123456789" not in _digits(text.replace("1234567890", ""))


def test_a_link_a_note_a_field_and_a_bookmark(tmp_path):
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((60, 72), "Plain page with enough words on it to count as one.")
    page.insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(60, 60, 200, 80),
                      "uri": "https://example.com/?id=123-456-789"})
    page.add_text_annot((100, 200), "Number 123 456 789")
    widget = fitz.Widget()
    widget.field_name, widget.field_type = "a", fitz.PDF_WIDGET_TYPE_TEXT
    widget.rect, widget.field_value = fitz.Rect(60, 300, 300, 320), "123 456789"
    page.add_widget(widget)
    doc.set_toc([[1, "File 123 456 789 notes", 1]])
    src, out = tmp_path / "in.pdf", tmp_path / "out.pdf"
    doc.save(str(src))
    ok, message = PDFRedactor().redact_pdf(src, out, [RedactionItem(1, "123456789")])
    assert ok, message
    with fitz.open(str(out)) as done:
        assert done[0].get_links() == [] and list(done[0].annots()) == [] and list(done[0].widgets()) == []
        assert done.get_toc()[0][1] == "File [REDACTED] notes"


def test_one_row_for_one_number_on_a_line():
    from pii_orchestrator import PIIOrchestrator
    rows = PIIOrchestrator("Jane Citizen", require_ner=True).detect_pii_in_text(
        "VSN: 123456789 (VSN 123 456 789)", 1)
    assert len([m for m in rows if _digits(m.text) == "123456789"]) == 1
