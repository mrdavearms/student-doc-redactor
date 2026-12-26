"""
A selected name that a person could still read in a de-identified copy, because
the PDF stores its letters differently from the way detection reports them.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

import unicodedata
from pathlib import Path
from types import SimpleNamespace

import pytest

import src.services.deidentification_service as ds
from binary_resolver import resolve_libreoffice
from src.core.pseudonym_map import PseudonymMap
from src.core.text_deidentifier import deidentify_text, verify_deidentified
from tests.deid_helpers import UNICODE_FONT, pdf, person, run

PAD = "Progress in number work was steady and attendance was regular."
needs_font = pytest.mark.skipif(not Path(UNICODE_FONT).exists(), reason="no Unicode font")


def _clean(text, *names, student="Zorro Quill"):
    chosen = [SimpleNamespace(text=n, category="Student name") for n in names]
    out, _ = deidentify_text(text, chosen, PseudonymMap(student))
    return out


# (as the document stores it, as detection reports it)
SPELLINGS = [
    ("Jose\u0301", "José"), ("Rene\u0301e", "Renée"), ("So\ufb01a", "Sofia"),
    ("Gri\ufb03n", "Griffin"), ("Quill\u00adfeather", "Quillfeather"),
    ("Quill\u00ad\nfeather", "Quillfeather"),
    ("Quill\u200bfeather", "Quillfeather"), ("Zor\u200dro", "Zorro"),
    ("Zor\ufeffro", "Zorro"), ("Zorro\u00a0Quill", "Zorro Quill"),
    ("Zorro\u2009Quill", "Zorro Quill"), ("Zorro\u200bQuill", "Zorro Quill"),
    ("O\u2019Brien", "O'Brien"), ("O\u02bcBrien", "O'Brien"), ("O\u00b4Brien", "O'Brien"),
    ("\uff3a\uff4f\uff52\uff52\uff4f", "Zorro"),
]


@pytest.mark.parametrize("stored, reported", SPELLINGS)
def test_every_stored_spelling_is_replaced(stored, reported):
    out = _clean(f"Seen: {stored} today.", reported, student=reported)
    assert out == "Seen: [Student] today."


@pytest.mark.parametrize("stored, reported", SPELLINGS)
def test_the_check_reads_it_the_way_a_person_does(stored, reported):
    """Whatever replacement did: the check must not depend on it."""
    assert verify_deidentified(f"Seen: {stored} today.", [reported]) == [reported]


def test_a_name_picked_in_its_stored_spelling_works_too():
    assert _clean("José came. Jose\u0301 left.", "Jose\u0301") == "[Student] came. [Student] left." \
        or "Jos" not in _clean("José came. Jose\u0301 left.", "Jose\u0301")


@pytest.mark.parametrize("text, name", [
    ("Ann attended the Annual review.", "Ann"),
    ("The An\u00adnual review for Ann.", "Ann"),
    ("A scien\u00adtific plan for Tif.", "Tif"),
    ("The of\ufb01ce rang Fi.", "Fi"),
    ("Do not go. Mr Do left.", "Do"),
])
def test_a_longer_ordinary_word_is_neither_replaced_nor_reported(text, name):
    out = _clean(text, name, student=name)
    assert verify_deidentified(out, [name], ["[Student]"]) == []
    for word in ("Annual", "scientific", "office"):
        if word in unicodedata.normalize("NFKC", text).replace("\u00ad", ""):
            assert word in out


def test_two_people_told_apart_by_stored_spelling_are_one():
    pmap = PseudonymMap("José Quill", parent_names=["Kate O’Brien"])
    assert pmap.register_person("Jose\u0301 Quill") == "[Student]"
    assert pmap.register_person("Kate O'Brien") == "[Parent]"
    assert len(pmap.key_entries()) == 2


@needs_font
@pytest.mark.parametrize("stored, reported", [
    ("Jose\u0301", "José"), ("So\ufb01a", "Sofia"), ("Quill\u00adfeather", "Quillfeather")])
def test_in_a_real_pdf(tmp_path, stored, reported):
    doc = pdf(tmp_path / "report.pdf", [f"Report for {stored} today.", PAD], font=UNICODE_FONT)
    r = run(tmp_path, {doc: [person(reported, "Student name")]},
            student=reported).document_results[0]
    assert r.success, r.verification_failures
    text = unicodedata.normalize("NFKC", r.output_path.read_text()).replace("\u00ad", "")
    assert reported not in text and "[Student]" in text


@needs_font
def test_a_missed_replacement_sets_the_file_aside(tmp_path, monkeypatch):
    monkeypatch.setattr(ds, "deidentify_text", lambda text, *a: (text, 1))
    doc = pdf(tmp_path / "report.pdf", ["Report for So\ufb01a.", PAD], font=UNICODE_FONT)
    r = run(tmp_path, {doc: [person("Sofia")]}, student="Sofia Quill").document_results[0]
    assert r.success is False and r.quarantine_path


@pytest.mark.skipif(not resolve_libreoffice(), reason="LibreOffice not installed")
def test_a_word_file_with_combining_accents(tmp_path):
    """The reviewer's case, through the real converter and the API."""
    from docx import Document
    from fastapi.testclient import TestClient
    from backend.main import app
    client = TestClient(app)
    word = Document()
    for line in ("Report for Jose\u0301 Quill.", "Jose\u0301 enjoys art.", PAD):
        word.add_paragraph(line)
    word.save(str(tmp_path / "letter.docx"))
    docs = client.post("/api/folder/process", json={"folder_path": str(tmp_path)}
                       ).json()["converted_files"]
    found = client.post("/api/pii/detect", json={
        "pdf_paths": docs, "student_name": "José Quill"}).json()["documents"][0]["matches"]
    r = client.post("/api/deidentify", json={
        "folder_path": str(tmp_path), "student_name": "José Quill", "documents": docs,
        "selected_keys": [f"{docs[0]}_{i}" for i in range(len(found))],
    }).json()["document_results"][0]
    assert r["success"], r["verification_failures"]
    text = unicodedata.normalize("NFC", Path(r["output_path"]).read_text())
    assert "José" not in text and "[Student] enjoys art." in text


# ── The app's own words are not the document's ──────────────────────────

@pytest.mark.parametrize("student, line", [
    ("Tim Page", "Tim Page enjoys art. Mr Page rang."),
    ("Tim Student", "Tim Student enjoys art. Student rang."),
    ("Tim Parent", "Tim Parent enjoys art. Mr Parent rang."),
    ("Tim Person", "Tim Person enjoys art. Mr Person rang."),
    ("Tim Copy", "Tim Copy enjoys art. Mr Copy rang."),
])
def test_a_surname_the_app_also_writes(tmp_path, student, line):
    doc = pdf(tmp_path / "report.pdf", [line, PAD])
    surname = student.split()[1]
    r = run(tmp_path, {doc: [person(student, "Student name"), person(surname, "Student name")]},
            student=student).document_results[0]
    assert r.success, r.verification_failures
    assert "[Student] enjoys art." in r.output_path.read_text()


def test_the_word_page_in_the_document_is_still_checked(tmp_path, monkeypatch):
    monkeypatch.setattr(ds, "deidentify_text", lambda text, *a: (text, 1))
    doc = pdf(tmp_path / "report.pdf", ["Mr Page rang."])
    r = run(tmp_path, {doc: [person("Page")]}, student="Tim Page").document_results[0]
    assert r.success is False


# ── Two-letter names (fault 3) ──────────────────────────────────────────

def test_both_spellings_of_a_two_letter_name_are_replaced(tmp_path):
    doc = pdf(tmp_path / "report.pdf", ["MEI LI", "Ms Li spoke. LI attended. She likes li."])
    r = run(tmp_path, {doc: [person("Li"), person("LI"), person("Mei"), person("MEI")]},
            student="Mei Li").document_results[0]
    assert r.success, r.verification_failures
    text = r.output_path.read_text()
    assert "LI" not in text and "Li" not in text and "likes li" in text


# ── Signs beside a name, hidden characters inside one (security review) ──

SIGNS = ["\u00b2", "\u00b9", "\u2083", "\u2122", "\u2120", "\u2460", "\u24d0", "\u00aa", "\u02e2",
         "\u2474", "\u00bd", "\u2163", "\u338f"]


@pytest.mark.parametrize("sign", SIGNS)
@pytest.mark.parametrize("name", ["Quill", "Li", "Young"])
def test_a_sign_beside_a_name_does_not_hide_it(sign, name):
    for stored in (f"{name}{sign}", f"{sign}{name}"):
        out = _clean(f"Seen: {stored} today.", name, student=name)
        assert name not in out and "[Student]" in out
        assert verify_deidentified(f"Seen: {stored} today.", [name]) == [name]


@pytest.mark.parametrize("selected", [
    "Zorro\u200bQuill", "Zorro\u200dQuill", "Zorro\u2060Quill", "Zorro\ufeffQuill"])
def test_a_hidden_character_in_the_selected_name(selected):
    text = "Zorro Quill came. ZorroQuill left. Zorro\u200bQuill rang. Zorro\u2060Quill sat."
    out = _clean(text, selected)
    assert "Zorro" not in out and "Quill" not in out
    assert verify_deidentified("Zorro Quill came.", [selected]) == [selected]


@pytest.mark.parametrize("selected, text", [
    ("L\u200bi", "Li ran."), ("Yo\u200bung", "Young ran."), ("Li\u200b", "Li ran."),
    ("Quill", "Zorro\u2060Quill ran."), ("Quill", "Zorro\u00adQuill ran.")])
def test_hidden_characters_in_short_and_common_names(selected, text):
    out = _clean(text, selected, student="Zorro Quill")
    assert not any(n in out for n in ("Li", "Young", "Quill"))
    assert verify_deidentified(text, [selected]) == [selected]


@pytest.mark.parametrize("stored", [
    "Quill\u00ad\nFEATHER", "QUILL\u00ad FEATHER", "Quill\u00ad\n\u00c9toile", "Zo\u00ad\n\u00eb"])
def test_a_soft_hyphen_before_any_letter(stored):
    name = stored.replace("\u00ad", "").replace("\n", "").replace(" ", "")
    out = _clean(f"Seen: {stored} today.", name, student=name)
    assert out == "Seen: [Student] today."
    assert verify_deidentified(f"Seen: {stored} today.", [name]) == [name]


@pytest.mark.parametrize("text, name", [
    ("Di\ufb00erent work.", "Di"), ("Stu\ufb00 to do.", "Stu"), ("5 m\u00b2 of H\u2082O.", "Mo"),
    ("The An\u00ad\nnual review.", "Ann")])
def test_joined_letters_do_not_end_a_word(text, name):
    assert verify_deidentified(text, [name]) == []
    assert "[" not in _clean(text, name, student=name)


def test_the_text_reads_as_one_whole_would():
    """Read piece by piece, to keep track of places, but with the same result."""
    from document_text import normalise
    from pii_detector import _normalise_text
    for text in ("Jose\u0301 a\u0302\u0301 q\u0323\u0307", "\u1112\u1161\u11ab\uae00", "\uff76\uff9e",
                 "\u201cHi\u201d \u2018x\u2019 \u2026 \ufb03 \uff21\uff11 \u00a0x\u2028y"):
        assert normalise(text) == _normalise_text(text)


def _forget_boundaries(monkeypatch):
    """The first reported fault, put back: joined text with no gap kept. A
    two-letter name shows it: a digit does not hide a longer one (name_pattern)."""
    import document_text
    monkeypatch.setattr(document_text, "_stands_apart", lambda c: False)


@needs_font
def test_a_fault_in_reading_the_text_does_not_blind_the_check(tmp_path, monkeypatch):
    _forget_boundaries(monkeypatch)
    doc = pdf(tmp_path / "report.pdf", ["Report for Li\u00b2 today.", PAD], font=UNICODE_FONT)
    r = run(tmp_path, {doc: [person("Li")]}, student="Mei Li").document_results[0]
    assert r.success is False and r.quarantine_path


@pytest.mark.parametrize("mode", ["blackout", "deidentify"])
def test_the_paste_check_is_not_blinded_either(monkeypatch, mode):
    from src.core.pseudonym_map import PseudonymMap as ServiceMap
    from src.services.text_cleanup_service import blackout, deidentify_paste
    chosen = [SimpleNamespace(text="Li", category="Student name")]

    def leftovers():
        if mode == "blackout":
            return blackout("Li\u00b2 came.", chosen)[2]
        return deidentify_paste("Li\u00b2 came.", chosen, ServiceMap("Mei Li"))[2]
    assert leftovers() == []
    _forget_boundaries(monkeypatch)
    assert leftovers() == ["Li"]
