"""Faults an independent review found around the files a run reads and writes."""
import fitz
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from src.core.filename_pii import holds_name

client = TestClient(app)
BODY = "Student: Zorro Quill\nZorro Quill enjoys reading and is making steady progress in class."


def _pdf(path, text=BODY):
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    path.write_bytes(data)


def _scan(folder, student="Zorro Quill"):
    prepared = client.post("/api/folder/process", json={"folder_path": str(folder)}).json()
    names = {"student_name": student, "parent_names": []}
    found = client.post("/api/pii/detect", json={"pdf_paths": prepared["pdf_files"], **names}).json()
    return {"folder_path": str(folder), "documents": [d["path"] for d in found["documents"]],
            "selected_keys": [f"{d['path']}_{i}" for d in found["documents"] for i in range(len(d["matches"]))],
            "folder_action": None, "detected_pii": {}, **names}


@pytest.fixture(params=["/api/redact", "/api/deidentify"])
def run(request):
    return lambda body, **over: client.post(request.param, json={**body, **over}).json()


def test_a_file_changed_after_the_scan_is_refused_and_the_others_go_on(tmp_path, run):
    _pdf(tmp_path / "a.pdf")
    _pdf(tmp_path / "b.pdf")
    body = _scan(tmp_path)
    _pdf(tmp_path / "a.pdf", BODY + "\nTom Baker sat beside Priya Raman.")
    a, b = run(body)["document_results"]
    assert not a["success"] and "changed after it was scanned" in a["error_message"]
    assert a["output_path"] is None and b["success"]


def test_a_file_only_touched_after_the_scan_is_fine(tmp_path, run):
    import os
    _pdf(tmp_path / "a.pdf")
    body = _scan(tmp_path)
    os.utime(tmp_path / "a.pdf", (1, 1))
    assert run(body)["document_results"][0]["success"]


def test_overwrite_never_deletes_what_the_user_put_in_the_folder(tmp_path, run):
    _pdf(tmp_path / "a.pdf")
    kept = []
    for name in ("redacted", "deidentified"):
        (tmp_path / name / "mine").mkdir(parents=True)
        kept.append(tmp_path / name / "mine" / "notes.txt")
        kept[-1].write_text("my own notes")
    assert run(_scan(tmp_path), folder_action="overwrite")["document_results"][0]["success"]
    assert all(p.read_text() == "my own notes" for p in kept)


def test_a_very_long_file_name_still_gets_a_copy(tmp_path, run):
    _pdf(tmp_path / f"{'r' * 251}.pdf")
    result = run(_scan(tmp_path))["document_results"][0]
    assert result["success"], result["error_message"]


def test_the_log_never_replaces_the_copy(tmp_path):
    _pdf(tmp_path / "plan.pdf")
    done = client.post("/api/deidentify", json={
        **_scan(tmp_path), "custom_output_path": str(tmp_path),
        "custom_output_filename": "Deidentification_log.txt"}).json()
    path = done["document_results"][0]["output_path"]
    assert "enjoys reading" in open(path, encoding="utf-8").read()
    assert path != done["log_path"]


@pytest.mark.parametrize("stem,people", [
    ("willsmithreport", ["Will Smith"]), ("graceleereport", ["Grace Lee"]),
    ("reportwillsmith", ["Will Smith"]), ("willreport", ["Will Smith"]),
    ("readingwillreport", ["Will Smith"])])
def test_joined_everyday_names_are_seen(stem, people):
    assert holds_name(stem, people)


@pytest.mark.parametrize("stem", ["willing", "progress report", "smithereens", "artwork"])
def test_an_everyday_word_that_contains_one_is_not(stem):
    assert not holds_name(stem, ["Will Smith", "Grace Lee", "Art Vance"])


def test_redact_says_a_joined_name_is_in_the_file_name(tmp_path):
    _pdf(tmp_path / "willsmithreport.pdf", BODY.replace("Zorro Quill", "Will Smith"))
    done = client.post("/api/redact", json=_scan(tmp_path, "Will Smith")).json()
    assert done["document_results"][0]["name_may_be_in_file_name"] is True
