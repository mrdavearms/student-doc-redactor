"""
A selected name must go however the PDF stores it, and the finished file's own
text is read again before it may be called redacted.

A PDF can keep "Zoë" as "Zoe" plus a combining mark, "Sofia" with one "fi"
character, or a soft hyphen inside a surname. Search missed all three, and so
did the check, which read only the picture of the page.
"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

import unicodedata

import fitz
import pytest

from redactor import PDFRedactor, RedactionItem, _pii_visible_in_text
from src.core.pii_detector import PIIMatch
from src.services.redaction_service import RedactionRequest, RedactionService
from test_redaction_residue import _tesseract_available

needs_tesseract = pytest.mark.skipif(not _tesseract_available(), reason="Tesseract not installed")

NFD_ZOE = "Zoe\u0308"
FILLER = ["The reading program continued across the whole of term three.",
          "Progress in number work was steady and attendance was regular."]


def _pdf(path, lines, extra=None):
    doc = fitz.open()
    page = doc.new_page()
    # Embedded, because the built-in fonts have no combining marks.
    page.insert_font(fontname="uni", fontbuffer=fitz.Font("cjk").buffer)
    for i, line in enumerate(lines + FILLER):
        page.insert_text((60, 72 + 26 * i), line, fontsize=12, fontname="uni")
    if extra:
        extra(page)
    doc.save(str(path))
    doc.close()
    return path


def _run(folder, path, texts, service=None):
    matches = [PIIMatch(text=t, category="Student name", confidence=0.95, page_num=1,
                        line_num=1, context="") for t in texts]
    results = (service or RedactionService()).execute(RedactionRequest(
        folder_path=folder, student_name="Nobody Here", documents=[path],
        detected_pii={path: {"matches": matches, "text_data": {"ocr_pages": []}}},
        user_selections={f"{path}_{i}": True for i in range(len(matches))}))
    return results.document_results[0]


def _text(path):
    with fitz.open(str(path)) as doc:
        return "\n".join(p.get_text() for p in doc)


STORED = [
    (["Report for Zoe\u0308 today.", "Zoe\u0308 enjoys art."], ["Zo\u00eb"], "Zo"),
    (["Report for So\ufb01a today.", "So\ufb01a enjoys art."], ["Sofia"], "So\ufb01"),
    (["Report for Tom Gri\ufb03n.", "Mr Gri\ufb03n agrees."], ["Tom Griffin", "Griffin"], "Gri\ufb03"),
    (["Report on Quill\u00adfeather today."], ["Quillfeather"], "feather"),
    (["Report on Quill\u00ad", "feather today."], ["Quillfeather"], "feather"),
    (["Report on Smith\u00adJones today."], ["Jones"], "Jones"),
]


@needs_tesseract
@pytest.mark.parametrize("lines,selected,leftover", STORED)
def test_a_name_is_removed_however_it_is_stored(tmp_path, lines, selected, leftover):
    result = _run(tmp_path, _pdf(tmp_path / "report.pdf", lines), selected)
    assert result.success, result.verification_failures
    text = _text(result.output_path)
    assert leftover not in text
    assert "Report" in text and "today" in text or "agrees" in text
    assert "The reading program continued" in text


@pytest.mark.parametrize("lines,selected,leftover", STORED)
def test_the_finished_files_text_is_checked(tmp_path, lines, selected, leftover):
    """The check alone, on a file nobody redacted."""
    pdf = _pdf(tmp_path / "x.pdf", lines)
    clean, failures = PDFRedactor().verify_text_layer(pdf, selected)
    assert clean is False and failures


def test_the_service_runs_the_text_check(tmp_path):
    """With every other check saying yes and nothing removed, it must fail."""
    import shutil
    service = RedactionService()
    r = service._redactor
    r.verify_redaction_ocr = lambda *a: (True, [])
    r.verify_no_hidden_residue = lambda *a: (True, [])

    def pretend(source, out, *a, **k):
        shutil.copy(source, out)
        return True, "ok"
    r.redact_pdf = pretend
    result = _run(tmp_path, _pdf(tmp_path / "report.pdf", ["For Zorro."]), ["Zorro"], service)
    assert result.success is False
    assert result.output_path is None
    assert result.quarantine_path.name.endswith(".UNVERIFIED.pdf")


def test_the_text_check_fails_closed(tmp_path):
    junk = tmp_path / "x.pdf"
    junk.write_bytes(b"not a pdf")
    clean, failures = PDFRedactor().verify_text_layer(junk, ["Zorro"])
    assert clean is False and failures


@needs_tesseract
@pytest.mark.parametrize("selected,line", [
    (["Ann"], "Annual plan. Ann\u2019s work. The \ufb01nal pl\u0061\u0301n for Joanne."),
    (["Young"], "Mr Young met young people. The \ufb01nal younger group."),
    (["Li"], "Ms Li checked the literacy \ufb01le. Liam and Lily li\u0301ved."),
    (["Fin"], "Fin read the \ufb01nal \ufb01ne print."),
])
def test_ordinary_words_do_not_quarantine_or_go(tmp_path, selected, line):
    result = _run(tmp_path, _pdf(tmp_path / "report.pdf", [line]), selected)
    assert result.success, result.verification_failures
    assert result.not_fully_checked is False
    text = unicodedata.normalize("NFKC", _text(result.output_path))
    for word in ("Annual", "Joanne", "young people", "younger", "literacy", "file",
                 "Liam", "Lily", "final", "fine print"):
        if word in unicodedata.normalize("NFKC", line):
            assert word in text


class TestVisibleInText:

    @pytest.mark.parametrize("pii,text", [
        ("Zo\u00eb", f"for {NFD_ZOE} today"), (NFD_ZOE, "for Zo\u00eb today"),
        ("Sofia", "for So\ufb01a today"), ("Griffin", "Gri\ufb03n's"),
        ("Quillfeather", "Quill\u00adfeather"), ("Quillfeather", "Quill\u200bfeather"),
        ("Quillfeather", "Quill\u00ad\nfeather"), ("Li", "Mei\u200bLi"),
        ("Smith", "Smith\u00adJones"), ("Smith Jones", "Smith\u00adJones"),
        ("Li", "Li\u00b2"), ("Zo\u00eb", "Zo\u00eb1"), ("Zorro", "\uff3a\uff4f\uff52\uff52\uff4f"),
        ('Joseph "Joe" Bloggs', "Joseph \u201cJoe\u201d Bloggs"),
    ])
    def test_seen(self, pii, text):
        assert _pii_visible_in_text(pii, text)

    @pytest.mark.parametrize("pii,text", [
        ("Ann", "\ufb01nal Annual"), ("Li", "\ufb01ne li\u00adteracy Lily"),
        ("Young", "young \ufb01sh"), ("Sofia", "So\ufb01an"), ("Li", "Li1"),
    ])
    def test_not_seen(self, pii, text):
        assert not _pii_visible_in_text(pii, text)


def test_a_note_and_a_bookmark_in_the_other_form_go_too(tmp_path):
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((60, 72), "Plain page with enough words on it.")
    page.add_text_annot((100, 200), f"Ask {NFD_ZOE} about this")
    doc.set_toc([[1, f"Report for {NFD_ZOE}", 1]])
    src, out = tmp_path / "in.pdf", tmp_path / "out.pdf"
    doc.save(str(src))
    ok, message = PDFRedactor().redact_pdf(src, out, [RedactionItem(1, "Zo\u00eb")])
    assert ok, message
    with fitz.open(str(out)) as redacted:
        assert list(redacted[0].annots()) == []
        assert redacted.get_toc()[0][1] == "Report for [REDACTED]"
