"""Requests that must be refused with a clear answer, not half done or a crash."""
import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

import fitz
import pytest
from fastapi.testclient import TestClient

from backend import main
from pii_detector import PIIMatch

client = TestClient(main.app, raise_server_exceptions=False)
NAMES = {"student_name": "Zorro Quill"}


@pytest.fixture
def doc(tmp_path):
    path = tmp_path / "report.pdf"
    with fitz.open() as pdf:
        pdf.new_page().insert_text((50, 50), "Zorro Quill came.")
        pdf.save(str(path))
    main._detection_cache[str(path)] = {
        "matches": [PIIMatch(text="Zorro Quill", category="Student name", confidence=1.0,
                             page_num=1, line_num=1, context="", source="regex")],
        "text_data": {"pages": {1: {"text": "Zorro Quill came."}}, "ocr_pages": []}}
    yield path
    main._detection_cache.clear()


def _run(route, doc, keys):
    return client.post(route, json={"folder_path": str(doc.parent), "documents": [str(doc)],
                                    "selected_keys": keys, **NAMES})


@pytest.mark.parametrize("route", ["/api/redact", "/api/deidentify"])
def test_a_selection_the_engine_does_not_know(doc, route):
    """It would be left readable, and the run would say it worked."""
    r = _run(route, doc, [f"{doc}_0", f"{doc}_1", f"{doc}_1", "/elsewhere/Orla.pdf_0", f"{doc}_-1"])
    assert r.status_code == 400
    assert "3 " in r.json()["detail"] and "Orla" not in r.json()["detail"]
    assert [p.name for p in doc.parent.iterdir()] == ["report.pdf"]
    assert _run(route, doc, [f"{doc}_0"]).status_code == 200


@pytest.mark.parametrize("mode", ["blackout", "deidentify"])
def test_an_unknown_selection_in_pasted_text(mode):
    main._detection_cache[main.PASTE_KEY] = {
        "matches": [], "text_data": {"pages": {1: {"text": "Zorro Quill"}}, "ocr_pages": []}}
    r = client.post("/api/text/clean", json={
        "mode": mode, "selected_keys": [f"{main.PASTE_KEY}_0"], **NAMES})
    main._detection_cache.clear()
    assert r.status_code == 400 and "1 " in r.json()["detail"]


NUL, LONE, LONG = "/tmp/a\x00b", "/tmp/a\ud800b", "/tmp/" + "a" * 400
CALLS = {
    "/api/folder/process": lambda p: {"folder_path": p},
    "/api/file/process": lambda p: {"file_path": p + ".pdf"},
    "/api/folder/validate": lambda p: {"folder_path": p},
    "/api/file/validate": lambda p: {"file_path": p + ".pdf"},
    "/api/folder/open": lambda p: {"folder_path": p},
    "/api/pii/detect": lambda p: {"pdf_paths": [p], **NAMES},
    "/api/redact": lambda p: {"folder_path": p, "documents": [], "selected_keys": [], **NAMES},
    "/api/deidentify": lambda p: {"folder_path": "/tmp", "custom_output_path": p,
                                  "documents": [], "selected_keys": [], **NAMES},
    "/api/output/read": lambda p: {"output_folder": "/tmp", "file_path": p},
    "/api/cleanup/list": lambda p: {"output_path": p},
    "/api/cleanup": lambda p: {"output_folder": "/tmp", "file_paths": [p]},
    "/api/text/save": lambda p: {"path": p + ".txt", "text": "x", "kind": "txt"},
}


@pytest.mark.parametrize("path", [NUL, LONE, LONG], ids=["nul", "lone surrogate", "too long"])
@pytest.mark.parametrize("route", CALLS)
def test_a_path_no_file_can_have(route, path):
    import json
    if path == LONE and os.name == "nt":
        pytest.skip("Windows allows it")
    r = client.post(route, content=json.dumps(CALLS[route](path)),
                    headers={"content-type": "application/json"})
    assert r.status_code == 400, r.text
    assert isinstance(r.json()["detail"], str) and "Errno" not in r.text and "aaa" not in r.text


def test_other_bad_requests_answer_as_before():
    assert client.post("/api/folder/process", json={}).status_code == 422


@pytest.mark.parametrize("kind", ["txt", "pdf"])
def test_text_that_cannot_be_written_leaves_no_file(tmp_path, kind):
    import json
    out = tmp_path / f"a.{kind}"
    r = client.post("/api/text/save", content=json.dumps(
        {"path": str(out), "text": "Good \ud800 text", "kind": kind}),
        headers={"content-type": "application/json"})
    assert r.status_code == 400 and not out.exists()


def test_the_warning_about_another_file_does_not_say_whose_it_is():
    """"document_redacted.pdf" may well be another student's."""
    from src.services.earlier_outputs import OLDER_FILE_LOG_REASON, stale_warning
    for text in (stale_warning(["a.pdf"], "redacted"), stale_warning(["a.pdf", "b.pdf"], "redacted")):
        assert "similar name" in text and "another document" in text
    assert "another document" in OLDER_FILE_LOG_REASON
