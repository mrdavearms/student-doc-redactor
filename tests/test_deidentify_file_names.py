"""
What a de-identify run writes: no name in a file name or in the shareable log,
nobody else's file overwritten, and no output without its key.
"""
import re
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

import pytest

import src.services.deidentification_service as ds
from src.services.deidentification_service import (
    DeidentificationService, KeyFolderNotWritableError)
from tests.deid_helpers import pdf, person, request, run

needs_links = pytest.mark.skipif(os.name == "nt", reason="links need rights on Windows")


def _names(folder):
    return sorted(p.name for p in folder.iterdir())


# ── Names in file names and the log (fault 4) ───────────────────────────

def test_a_classmate_in_the_file_name(tmp_path):
    a = pdf(tmp_path / "Incident Hannah Whitlock.pdf", ["Hannah Whitlock was there."])
    b = pdf(tmp_path / "Whitlock meeting.pdf", ["Zorro Quill came."])
    results = run(tmp_path, {a: [person("Hannah Whitlock")], b: [person("Zorro Quill")]})
    assert all(r.success for r in results.document_results)
    # Found in one document, taken out of the name of the other.
    assert _names(results.output_folder) == [
        "Incident_deidentified.txt", "meeting_deidentified.txt"]
    for name in ("Hannah", "Whitlock"):
        assert name not in results.log_content
    key = results.key_file_path.read_text()
    assert "Incident Hannah Whitlock.pdf" in key and "Whitlock meeting.pdf" in key


def test_a_file_that_was_never_read_is_a_number_in_the_log(tmp_path):
    doc = pdf(tmp_path / "report.pdf", ["Zorro Quill came."])
    results = run(tmp_path, {doc: [person("Zorro Quill")]}, unprocessed_files=[
        tmp_path / "Orla Vance damaged.pdf", tmp_path / "Hugh Marlow.DOCX"])
    log = results.log_content
    assert "- File 2 of 3, a PDF: NOT CHECKED:" in log
    assert "- File 3 of 3, a Word document: NOT CHECKED:" in log
    assert not any(n in log for n in ("Orla", "Vance", "damaged", "Hugh", "Marlow"))
    key = results.key_file_path.read_text()
    section = key[key.index("WHICH FILE CAME FROM WHICH"):]
    for real, number in (("Orla Vance damaged.pdf", "File 2 of 3"), ("Hugh Marlow.DOCX", "File 3 of 3")):
        assert any(real in line and number in line for line in section.splitlines())


def test_a_document_with_no_text_is_a_number_in_the_log(tmp_path):
    doc = pdf(tmp_path / "Orla Vance.pdf", ["x"])
    results = run(tmp_path, {doc: [person("Zorro Quill")]},
                  text_data={"pages": {}, "ocr_pages": []})
    assert "File 1 of 1, a PDF" in results.log_content and "Orla" not in results.log_content
    assert "Orla Vance.pdf" in results.key_file_path.read_text()


def test_the_key_says_which_file_a_number_is_even_with_no_labels(tmp_path):
    doc = pdf(tmp_path / "report.pdf", ["Nothing here."])
    results = run(tmp_path, {doc: []}, student="", unprocessed_files=[tmp_path / "Orla Vance.pdf"])
    assert "Orla Vance.pdf" in results.key_file_path.read_text()


def test_a_chosen_name_is_kept_for_the_file_and_left_out_of_the_log(tmp_path, monkeypatch):
    doc = pdf(tmp_path / "report.pdf", ["Zorro Quill came."])
    out = tmp_path / "out"

    def go():
        return run(tmp_path, {doc: [person("Zorro Quill")]}, custom_output_path=out,
                   custom_output_filename="Orla Vance final.txt")
    results = go()
    assert results.document_results[0].output_path.name == "Orla Vance final.txt"
    assert "Orla" not in results.log_content and "File 1 of 1, a PDF" in results.log_content
    monkeypatch.setattr(ds, "verify_deidentified", lambda *a: ["Zorro"])
    results = go()
    assert results.document_results[0].quarantine_path.name.startswith("Orla Vance final")
    assert "Orla" not in results.log_content


def test_a_category_typed_by_hand_stays_out_of_the_log(tmp_path):
    doc = pdf(tmp_path / "report.pdf", ["Zorro Quill came. ABC123"])
    results = run(tmp_path, {doc: [person("ABC123", "Orla's code", source="manual"),
                                   person("Zorro Quill", "Manual", source="manual")]})
    assert "Orla" not in results.log_content and "[Manual]" in results.log_content


# ── Nobody else's file is overwritten (faults 11 and 13) ────────────────

def _save_as(tmp_path, chosen, **kw):
    doc = pdf(tmp_path / "report.pdf", ["Zorro Quill came."])
    results = run(tmp_path, {doc: [person("Zorro Quill")]},
                  custom_output_path=tmp_path / "out", custom_output_filename=chosen, **kw)
    return results.document_results[0]


def test_a_chosen_name_whose_ending_was_changed_does_not_overwrite(tmp_path):
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "Notes.txt").write_text("mine")
    r = _save_as(tmp_path, "Notes.docx")
    assert r.success and (tmp_path / "out" / "Notes.txt").read_text() == "mine"
    assert r.output_path.name == "Notes_2.txt"


@needs_links
@pytest.mark.parametrize("exists", [True, False])
def test_a_link_is_never_written_through(tmp_path, exists):
    outside = tmp_path / "outside.txt"
    if exists:
        outside.write_text("mine")
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "Final.txt").symlink_to(outside)
    r = _save_as(tmp_path, "Final.txt")
    assert r.success and not r.output_path.is_symlink()
    assert r.output_path.name == "Final_2.txt"
    assert outside.exists() is exists and (not exists or outside.read_text() == "mine")


@needs_links
def test_a_dangling_link_under_the_usual_name(tmp_path):
    doc = pdf(tmp_path / "report.pdf", ["Zorro Quill came."])
    out = tmp_path / "deidentified"
    out.mkdir()
    (out / "report_deidentified.txt").symlink_to(tmp_path / "outside.txt")
    r = run(tmp_path, {doc: [person("Zorro Quill")]}).document_results[0]
    assert r.output_path.name == "report_2_deidentified.txt"
    assert not (tmp_path / "outside.txt").exists()


def test_a_set_aside_file_from_before_is_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(ds, "verify_deidentified", lambda *a: ["Zorro"])
    doc = pdf(tmp_path / "report.pdf", ["Zorro Quill came."])
    first = run(tmp_path, {doc: [person("Zorro Quill")]}).document_results[0].quarantine_path
    first.write_text("checked by hand")
    second = run(tmp_path, {doc: [person("Zorro Quill")]}).document_results[0].quarantine_path
    assert second != first and first.read_text() == "checked by hand"


def test_a_file_that_appears_during_the_run_is_not_overwritten(tmp_path, monkeypatch):
    doc = pdf(tmp_path / "report.pdf", ["Zorro Quill came."])
    real = ds.deidentify_text

    def slow(*a):
        (tmp_path / "deidentified" / "report_deidentified.txt").write_text("mine")
        return real(*a)
    monkeypatch.setattr(ds, "deidentify_text", slow)
    r = run(tmp_path, {doc: [person("Zorro Quill")]}).document_results[0]
    assert r.success and r.output_path.name == "report_2_deidentified.txt"
    assert (tmp_path / "deidentified" / "report_deidentified.txt").read_text() == "mine"


# ── No output without its key (fault 14) ────────────────────────────────

def test_the_key_is_there_before_the_first_output(tmp_path, monkeypatch):
    doc = pdf(tmp_path / "report.pdf", ["Zorro Quill came."])
    real, seen = ds.deidentify_text, []

    def look(*a):
        seen.extend(p.read_text() for p in tmp_path.glob("DO-NOT-UPLOAD*"))
        return real(*a)
    monkeypatch.setattr(ds, "deidentify_text", look)
    results = run(tmp_path, {doc: [person("Zorro Quill")]})
    assert seen and "Zorro Quill" in seen[0]
    assert len(list(tmp_path.glob("DO-NOT-UPLOAD*"))) == 1
    assert "report.pdf" in results.key_file_path.read_text()


@pytest.mark.parametrize("older", [False, True])
def test_a_key_that_cannot_be_finished_leaves_nothing_behind(tmp_path, monkeypatch, older):
    doc = pdf(tmp_path / "report.pdf", ["Zorro Quill came."])
    out = tmp_path / "deidentified"
    if older:
        out.mkdir()
        (out / "report_deidentified.txt").write_text("an earlier run's")
    real = os.replace

    def refuse(src, dst, *a, **k):
        if "DO-NOT-UPLOAD" in str(dst):
            raise OSError("disk full")
        return real(src, dst, *a, **k)
    monkeypatch.setattr(os, "replace", refuse)
    written = []
    with pytest.raises(KeyFolderNotWritableError, match="Saving failed"):
        DeidentificationService().execute(
            request(tmp_path, {doc: [person("Zorro Quill")]}), on_output=written.append)
    assert written and not any(p.exists() for p in written)
    assert _names(tmp_path) == (["deidentified", "report.pdf"] if older else ["report.pdf"])
    if older:
        assert _names(out) == ["report_deidentified.txt"]


def test_no_key_is_left_when_there_is_nothing_to_put_in_it(tmp_path):
    doc = pdf(tmp_path / "report.pdf", ["Nothing here."])
    results = run(tmp_path, {doc: []}, student="")
    assert results.key_file_path is None
    assert not list(tmp_path.glob("*DO-NOT-UPLOAD*"))


# ── A name the app cannot vouch for (security review) ───────────────────

UNREAD = {
    "no pages": {"pages": {}, "ocr_pages": []},
    "blank pages": {"pages": {1: {"text": " \n"}, 2: {"text": ""}}, "ocr_pages": []},
    "one unread page": {"pages": {1: {"text": "Zorro Quill came."}, 2: {"text": ""}},
                        "ocr_pages": [], "unread_pages": [2]},
}


@pytest.mark.parametrize("text_data", UNREAD.values(), ids=UNREAD.keys())
@pytest.mark.parametrize("sets_aside", [False, True])
def test_a_document_not_fully_read_gets_a_neutral_name(tmp_path, monkeypatch, text_data, sets_aside):
    if sets_aside:
        monkeypatch.setattr(ds, "verify_deidentified", lambda *a: ["Zorro"])
    docs = [pdf(tmp_path / f"{name} incident.pdf", ["x"]) for name in ("Orla Vance", "Hugh Marlow")]
    results = run(tmp_path, {d: [person("Zorro Quill")] for d in docs}, text_data=text_data)
    for text in (results.log_content, *_names(results.output_folder)):
        assert not any(n in text for n in ("Orla", "Vance", "Hugh", "Marlow", "incident"))
    # A document with nothing in it and nothing wrong has no line in the log.
    if sets_aside or "unread_pages" in text_data or not text_data["pages"]:
        assert "File 1 of 2, a PDF" in results.log_content
    produced = [r.output_path or r.quarantine_path for r in results.document_results]
    if text_data["pages"]:
        assert all(p.name.startswith("Student document") for p in produced)
        assert len(set(produced)) == 2
    section = results.key_file_path.read_text().partition("WHICH FILE CAME FROM WHICH")[2]
    for number, doc in enumerate(docs, start=1):
        assert any(doc.name in line and f"File {number} of 2" in line
                   for line in section.splitlines())


def test_an_older_copy_beside_a_document_not_fully_read(tmp_path):
    doc = pdf(tmp_path / "Orla Vance incident.pdf", ["x"])
    for _ in range(2):
        results = run(tmp_path, {doc: [person("Zorro Quill")]}, text_data=UNREAD["one unread page"])
    assert results.document_results[0].output_path.name == "Student document_2_deidentified.txt"


@pytest.mark.parametrize("typed, name", [
    ("Hannah Whitlock", "Hannah Whitlock incident.pdf"), ("Hannah", "Hannah incident.pdf"),
    ("Hannah Whitlock", "Whitlock incident.pdf"), ("hannah whitlock", "HannahWhitlock_incident.pdf")])
@pytest.mark.parametrize("category", ["Manual", "Something typed"])
def test_a_name_added_by_hand_is_taken_out_of_the_file_name(tmp_path, typed, name, category):
    doc = pdf(tmp_path / name, [f"{typed} was there."])
    results = run(tmp_path, {doc: [person(typed, category, source="manual")]})
    assert results.document_results[0].output_path.name == "incident_deidentified.txt"
    assert "hannah" not in results.log_content.lower() and "whitlock" not in results.log_content.lower()


@pytest.mark.parametrize("typed, name, word", [
    ("spoke with Hannah today", "Hannah incident.pdf", "hannah"),
    ("grace", "grace incident.pdf", "grace"),
    ("grace", "Grace_incident.pdf", "grace"),
    ("met Zo\u00eb and Li there", "Zoe incident.pdf", "zoe"),
    ("met Zo\u00eb and Li there", "Li incident.pdf", "li"),
    ("lives with the support worker near the school", "School support plan.pdf", "support")])
@pytest.mark.parametrize("sets_aside", [False, True])
def test_any_word_added_by_hand_that_is_left_makes_the_name_neutral(
        tmp_path, monkeypatch, typed, name, word, sets_aside):
    """However long the entry is: a count of words does not say what is a name."""
    if sets_aside:
        monkeypatch.setattr(ds, "verify_deidentified", lambda *a: ["x"])
    doc = pdf(tmp_path / name, [f"{typed} was there."])
    results = run(tmp_path, {doc: [person(typed, "Manual", source="manual")]})
    r = results.document_results[0]
    for text in ((r.output_path or r.quarantine_path).name, results.log_content):
        assert word not in re.split(r"[^a-z]+", text.lower())
    if typed != "grace":   # taken out whole, so what is left can be kept
        assert (r.output_path or r.quarantine_path).name.startswith("Student document")
        assert "File 1 of 1, a PDF" in results.log_content
    assert name in results.key_file_path.read_text()


def test_a_word_added_by_hand_elsewhere_leaves_other_names_alone(tmp_path):
    doc = pdf(tmp_path / "Term 2 plan.pdf", ["spoke with Hannah today."])
    results = run(tmp_path, {doc: [person("spoke with Hannah today", "Manual", source="manual")]})
    assert results.document_results[0].output_path.name == "Term 2 plan_deidentified.txt"


# ── The check that decides the neutral name (security review) ───────────

@pytest.mark.parametrize("typed, name", [
    ("spoke with D'Arcy today", "darcy notes.pdf"), ("spoke with D\u2019Arcy, today", "D'arcy notes.pdf"),
    ("spoke with O'Brien today", "obrien notes.pdf"), ("(O'Brien) was seen there", "OBrien_notes.pdf"),
    ("spoke with Al-Amin today", "alamin notes.pdf"), ("spoke with Al-Amin today", "Amin notes.pdf"),
    ("spoke with Noe\u0308l today", "No\u00ebl report.pdf"), ("spoke with No\u00ebl today", "Noe\u0308l report.pdf"),
    ("spoke with Noe\u0308l today", "noel report.pdf"),
    ("spoke with Han\u00adnah today", "Hannah notes.pdf"), ("spoke with Han\u00ad\nnah today", "hannah notes.pdf"),
    ("spoke with Hannah today", "Han\u00adnah notes.pdf"), ("spoke with Hannah today", "hannahnotes.pdf"),
    ("li", "Li incident.pdf"), ("li", "LiIncident.pdf"), ("LI", "li incident.pdf"),
    ("spoke with li today", "Li_incident.pdf"), ("spoke with Li today", "li2026.pdf")])
def test_the_check_reads_names_as_the_matcher_does(tmp_path, typed, name):
    doc = pdf(tmp_path / name, ["Zorro Quill came."])
    results = run(tmp_path, {doc: [person(typed, "Manual", source="manual")]})
    assert results.document_results[0].output_path.name == "Student document_deidentified.txt"


def test_a_two_letter_name_inside_a_longer_word_does_not_count(tmp_path):
    doc = pdf(tmp_path / "Literacy plan.pdf", ["Zorro Quill came."])
    results = run(tmp_path, {doc: [person("li", "Manual", source="manual")]})
    assert results.document_results[0].output_path.name == "Literacy plan_deidentified.txt"


@pytest.mark.parametrize("name, who, neutral", [
    ("billyreport.pdf", {"student": "Billy Bob"}, True),
    ("hannahnotes.pdf", {}, True),
    ("whitlocknotes.pdf", {}, True),
    ("jennyreport.pdf", {"parent_names": ["Jenny Marsh"]}, True),
    ("tillycard.pdf", {"family_names": ["Tilly Marsh"]}, True),
    ("quillfeatherreview.pdf", {"organisation_names": ["Quillfeather Clinic"]}, True),
    ("li2report.pdf", {"student": "Mei Li"}, True),
    # A name that is an everyday word counts when the rest is one too.
    ("willreport.pdf", {"student": "Will Young"}, True),
    ("youngreport.pdf", {"student": "Will Young"}, True),
    # Everyday words that only contain a name, and titles, do not count.
    ("willing younger readers.pdf", {"student": "Will Young"}, False),
    ("annual planning.pdf", {"student": "Ann Quill"}, False),
    ("dr visit notes.pdf", {"parent_names": ["Dr Jenny Marsh"]}, False),
    ("to do list.pdf", {"student": "Jenny Do"}, False)])
def test_a_name_run_together_with_other_words(tmp_path, name, who, neutral):
    doc = pdf(tmp_path / name, ["Hannah Whitlock was there."])
    results = run(tmp_path, {doc: [person("Hannah Whitlock")]}, **who)
    output = results.document_results[0].output_path.name
    assert output == (f"{'Student document' if neutral else name[:-4]}_deidentified.txt")
    if neutral:
        assert name[:-4] not in results.log_content


@pytest.mark.parametrize("name, role", [("teacher notes.pdf", "Teacher"), ("principal.pdf", "Principal")])
def test_a_job_title_found_as_a_person_stays_in_a_file_name(tmp_path, name, role):
    doc = pdf(tmp_path / name, [f"{role} was there."])
    results = run(tmp_path, {doc: [person(role)]})
    assert results.document_results[0].output_path.name == f"{name[:-4]}_deidentified.txt"
