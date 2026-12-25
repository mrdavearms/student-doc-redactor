"""
Older outputs in the folder a run writes to. They are never deleted, and never
allowed to pass for this run's result.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

import fitz
import pytest

import src.services.deidentification_service as ds
from src.core.pii_detector import PIIMatch
from src.services.deidentification_service import DeidentificationService, DeidentifyRequest

NAME = "Zachary Quillfeather"
TEXT = f"{NAME} attended today."


def _pdf(path):
    doc = fitz.open()
    doc.new_page().insert_text((72, 100), TEXT)
    doc.save(str(path))
    doc.close()
    return path


def _inputs(docs, pages=True):
    match = PIIMatch(text=NAME, category="Student name", confidence=0.95,
                     page_num=1, line_num=1, context="")
    data = {"matches": [match], "text_data": {
        "pages": {1: {"text": TEXT, "method": "native"}} if pages else {}, "ocr_pages": []}}
    return dict(student_name=NAME, documents=list(docs),
                detected_pii={d: data for d in docs},
                user_selections={f"{d}_0": True for d in docs})


def _deidentify(folder, *docs, pages=True, **kw):
    return DeidentificationService().execute(DeidentifyRequest(
        folder_path=folder, **_inputs(docs, pages), **kw))


def _leftover(monkeypatch):
    monkeypatch.setattr(ds, "verify_deidentified", lambda *a: [NAME])


def _refuse_write(monkeypatch):
    def refuse(*a, **k):
        raise PermissionError("denied")
    monkeypatch.setattr(DeidentificationService, "_write_text", staticmethod(refuse))


def _crash(monkeypatch):
    def crash(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(ds, "deidentify_text", crash)


class TestDeidentifySaveAsOverAnOlderFile:

    def _run(self, tmp_path, older="Quillfeather final.txt", **kw):
        doc = _pdf(tmp_path / "report.pdf")
        out = tmp_path / "out"
        out.mkdir()
        if older:
            (out / older).write_text("an older copy")
        results = _deidentify(tmp_path, doc, custom_output_path=out,
                              custom_output_filename="Quillfeather final.txt", **kw)
        return results, results.document_results[0], out / "Quillfeather final.txt"

    @pytest.mark.parametrize("how", [_leftover, _refuse_write, _crash])
    def test_a_failed_run_points_it_out(self, tmp_path, monkeypatch, how):
        how(monkeypatch)
        results, r, older = self._run(tmp_path)
        assert r.success is False
        assert older.read_text() == "an older copy"
        assert r.stale_output_exists is True
        assert older.name in r.stale_output_warning
        assert "NOT made by this run" in r.stale_output_warning
        assert "- report.pdf: OLDER FILE LEFT IN PLACE:" in results.log_content
        # The log can be shared and the user's chosen name may hold a real one.
        line = next(l for l in results.log_content.splitlines() if "OLDER FILE" in l)
        assert "Quillfeather" not in line

    def test_a_document_with_no_text_points_it_out(self, tmp_path):
        _, r, _ = self._run(tmp_path, pages=False)
        assert r.success is False and r.stale_output_exists is True

    def test_nothing_is_said_when_there_is_none(self, tmp_path, monkeypatch):
        _leftover(monkeypatch)
        results, r, _ = self._run(tmp_path, older=None)
        assert r.success is False
        assert r.stale_output_exists is False and r.stale_output_warning is None
        assert "OLDER FILE" not in results.log_content

    def test_a_run_that_works_replaces_it(self, tmp_path):
        _, r, older = self._run(tmp_path)
        assert r.success and r.stale_output_exists is False
        assert "an older copy" not in older.read_text()
