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
    "1234567890", "0123456789", "123 456 7890", "0123 456 789", "1123-456-789",
    "123456788", "123 456 788", "12345678")]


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


def test_each_spelling_on_a_line_is_kept():
    """The review screen shows them as one row."""
    from pii_orchestrator import PIIOrchestrator
    rows = PIIOrchestrator("Jane Citizen", require_ner=True).detect_pii_in_text(
        "VSN: 123456789 (VSN 123 456 789)", 1)
    assert sorted(m.text for m in rows if _digits(m.text) == "123456789") == ["123 456 789", "123456789"]


# ── One table for every stage: selected, and how it stands in the document ──

SURROUNDED = [
    ("123456789", "VSN123456789"), ("123456789", "123456789Jane"), ("123 456 789", "VSN123456789Jane"),
    ("123456789", "ID123-456-789x"), ("123456789", "123456789-1"), ("123456789", "123 456 789-0"),
    ("123456789", "0-123-456-789"), ("123456789", "123.456.789.0"), ("123456789", "VSN_123_456_789_a"),
    ("2123 45670 1", "2123 45670 1-1"), ("2123456701", "2123-45670-1 1"), ("2123 45670 1", "Medicare2123456701/2"),
    ("0412 345 678", "Ph0412345678"), ("0412345678", "0412 345 678(mob)"), ("123 456 789A", "CRN 123456789A-1"),
    ("PA1234567", "PA 1234567x"),
]


def _core(text):
    return re.sub(r"[\W_]", "", text).lower()


class TestNeverPassedAsClean:
    """Anything selected is removed, or reported: in no stage is it neither."""

    @pytest.mark.parametrize("selected,written", SURROUNDED)
    def test_matching_replacing_and_checking(self, selected, written):
        text = f"Office copy {written} today."
        assert _pii_visible_in_text(selected, text)
        assert verify_deidentified(text, [selected]) == [selected]
        out, count = deidentify_text(
            text, [SimpleNamespace(text=selected, category="Student number")], PseudonymMap("Jane Citizen"))
        assert count == 1 and _core(selected) not in _core(out)
        assert verify_deidentified(out, [selected]) == []

    @needs_tesseract
    @pytest.mark.parametrize("scan", [False, True], ids=["text", "scan"])
    def test_redacting(self, tmp_path, scan):
        """One page for the whole table, each line its own number's."""
        path = _pdf(tmp_path / "a.pdf", [f"Line {chr(65 + i)} says {w} here" for i, (_, w) in enumerate(SURROUNDED)], scan)
        texts = [s for s, _ in SURROUNDED]
        redactor = PDFRedactor()
        ok, message = redactor.redact_pdf(path, tmp_path / "out.pdf", [RedactionItem(1, t) for t in texts])
        assert ok, message
        assert redactor.verify_redaction_ocr(tmp_path / "out.pdf", texts)[0]
        assert redactor.verify_no_hidden_residue(tmp_path / "out.pdf", texts)[0]
        with fitz.open(str(tmp_path / "out.pdf")) as doc:
            left = doc[0].get_text()
        if not scan:
            assert "Line A says" in left and not [t for t in texts if _core(t) in _core(left)]

    @needs_tesseract
    @pytest.mark.parametrize("scan", [False, True], ids=["text", "scan"])
    def test_a_file_nobody_redacted_is_reported(self, tmp_path, scan):
        for i, (selected, written) in enumerate(SURROUNDED):
            path = _pdf(tmp_path / f"{i}.pdf", [f"Office copy {written} today."], scan)
            assert not PDFRedactor().verify_redaction_ocr(path, [selected])[0], written

    @pytest.mark.parametrize("selected,written", SURROUNDED)
    def test_file_names(self, selected, written):
        from src.core.filename_pii import holds_name, strip_names_from_filename
        for stem in (f"Report {written}", f"Report_{written.replace(' ', '_')}_2025"):
            stem = stem.replace("/", "-")
            assert holds_name(stem, values=[selected])
            left = strip_names_from_filename(stem, "Jane Citizen", values=[selected])
            assert _core(selected) not in _core(left) and left.startswith("Report")
            assert not holds_name(left, values=[selected])


@needs_tesseract
@pytest.mark.parametrize("kind", ["redact", "deidentify"])
@pytest.mark.parametrize("name,expected", [
    ("Jane Citizen 123456789", "document"), ("Report 123_456_789 Citizen", "Report"),
    ("VSN123456789 plan", "VSN plan"), ("Plan 12-03-2015", "Plan"), ("Plan 1234567890", "Plan 1234567890")])
def test_a_ticked_number_is_not_in_the_output_name(tmp_path, kind, name, expected):
    path = _pdf(tmp_path / f"{name}.pdf", [
        "Support report for Jane Citizen", "VSN: 123 456 789", "Date of birth: 12/03/2015"])
    r = _run(kind, tmp_path, path, _detect(path))
    assert r.success, r.verification_failures
    left = r.output_path.stem.replace("_redacted", "").replace("_deidentified", "")
    assert left == expected or kind == "deidentify" and left == f"Student {expected}"


@needs_tesseract
def test_redact_says_when_a_name_may_be_in_the_file_name(tmp_path):
    lines = ["Support report for Jane Citizen", "Class teacher: Mr Quillfeather wrote this for the family."]
    for name, held in (("Quillfeather plan", True), ("Reading plan", False)):
        path = _pdf(tmp_path / f"{name}.pdf", lines)
        r = _run("redact", tmp_path, path, _detect(path))
        assert r.success and r.name_may_be_in_file_name is held
        assert r.output_path.name == f"{name}_redacted.pdf"   # said, not renamed


@needs_tesseract
def test_a_classmate_ticked_in_another_document_only(tmp_path):
    """The file name is checked against everything ticked in the run."""
    from src.services.redaction_service import RedactionRequest, RedactionService
    a = _pdf(tmp_path / "Plan.pdf", ["Report for Jane Citizen", "Sits with Mr Quillfeather in every class."])
    b = _pdf(tmp_path / "Quillfeather notes.pdf", ["Report for Jane Citizen", "A page that names nobody else at all."])
    pii = {doc: {"matches": (found := _detect(doc)).matches, "text_data": found.text_data} for doc in (a, b)}
    assert not any("Quillfeather" in m.text for m in pii[b]["matches"])
    results = RedactionService().execute(RedactionRequest(
        folder_path=tmp_path, student_name="Jane Citizen", documents=[a, b], detected_pii=pii,
        user_selections={f"{d}_{i}": True for d in (a, b) for i in range(len(pii[d]["matches"]))},
        custom_output_path=tmp_path / "out"))
    assert [r.name_may_be_in_file_name for r in results.document_results] == [False, True]


@pytest.mark.parametrize("values", [
    ["123456", "123 456 789"], ["456 789 012", "123 456 789"], ["12/03/2015", "2015 123456"]])
@pytest.mark.parametrize("turned", [False, True])
def test_values_that_overlap_in_a_file_name(values, turned):
    """Taking the short one out first must not leave half of the long one."""
    from src.core.filename_pii import strip_names_from_filename
    stem = {"123456": "Plan 123 456 789 x", "456 789 012": "Plan 123 456 789 012 x",
            "12/03/2015": "Plan 12-03-2015-123456 x"}[values[0]]
    values = values[::-1] if turned else values
    left = strip_names_from_filename(stem, "Jane Citizen", values=values)
    assert left == "Plan x"
