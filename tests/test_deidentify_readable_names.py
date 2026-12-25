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
