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
from src.services.redaction_service import RedactionRequest, RedactionService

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


# ── Folder mode, both pathways ──────────────────────────────────────────

class _Redact:
    suffix, folder = "_redacted.pdf", "redacted"

    @staticmethod
    def run(folder, *docs, fail=(), **kw):
        service = RedactionService()
        real = service._redactor.redact_pdf
        service._redactor.redact_pdf = lambda doc, *a, **k: (
            (False, "Error during redaction: x") if doc in fail else real(doc, *a, **k))
        service._redactor.verify_redaction_ocr = lambda *a: (True, [])
        service._redactor.verify_no_hidden_residue = lambda *a: (True, [])
        return service.execute(RedactionRequest(folder_path=folder, **_inputs(docs), **kw))


class _Deidentify:
    suffix, folder = "_deidentified.txt", "deidentified"

    @staticmethod
    def run(folder, *docs, fail=(), **kw):
        service = DeidentificationService()
        real = service._formatted_pages

        def pages(doc, *a, **k):
            if doc in fail:
                raise RuntimeError("boom")
            return real(doc, *a, **k)
        service._formatted_pages = pages
        return service.execute(DeidentifyRequest(folder_path=folder, **_inputs(docs), **kw))


@pytest.mark.parametrize("path", [_Redact, _Deidentify])
class TestAnEarlierRunInTheSameFolder:

    def test_a_failed_document_points_at_the_earlier_copy(self, tmp_path, path):
        doc = _pdf(tmp_path / "report.pdf")
        assert path.run(tmp_path, doc).document_results[0].success
        old = tmp_path / path.folder / f"report{path.suffix}"
        before = old.read_bytes()
        results = path.run(tmp_path, doc, fail=[doc])
        r = results.document_results[0]
        assert r.success is False
        assert r.stale_output_exists is True
        assert old.name in r.stale_output_warning
        assert r.earlier_output_exists is False      # the stronger warning covers it
        assert "OLDER FILE LEFT IN PLACE" in results.log_content
        assert old.read_bytes() == before

    def test_a_document_that_works_notes_every_earlier_copy(self, tmp_path, path):
        doc = _pdf(tmp_path / "report.pdf")
        first = path.run(tmp_path, doc).document_results[0]
        assert first.earlier_output_exists is False
        assert first.earlier_output_name is None and first.earlier_output_names == []
        second = path.run(tmp_path, doc).document_results[0]
        assert second.success and second.output_path.name == f"report_2{path.suffix}"
        assert second.earlier_output_exists is True
        assert second.earlier_output_name == f"report{path.suffix}"
        assert second.stale_output_exists is False
        third = path.run(tmp_path, doc).document_results[0]
        assert third.earlier_output_names == [f"report{path.suffix}", f"report_2{path.suffix}"]

    def test_this_runs_own_files_are_not_earlier_ones(self, tmp_path, path):
        """Both strip to 'report'; the first one's output is this run's."""
        a = _pdf(tmp_path / "Zachary report.pdf")
        b = _pdf(tmp_path / "Quillfeather report.pdf")
        ok, bad = path.run(tmp_path, a, b, fail=[b]).document_results
        assert ok.success and ok.earlier_output_exists is False
        assert bad.success is False and bad.stale_output_exists is False

    def test_other_documents_files_are_left_out(self, tmp_path, path):
        doc = _pdf(tmp_path / "report.pdf")
        out = tmp_path / path.folder
        out.mkdir()
        for name in (f"reports{path.suffix}", f"report_final{path.suffix}",
                     f"my report{path.suffix}", "report.txt",
                     "report_redacted.UNVERIFIED.pdf", "report_deidentified.UNVERIFIED.txt"):
            (out / name).write_text("x")
        assert path.run(tmp_path, doc).document_results[0].earlier_output_exists is False

    def test_an_original_is_not_an_earlier_output(self, tmp_path, path):
        doc = _pdf(tmp_path / "report.pdf")
        other = _pdf(tmp_path / "report_redacted.pdf")
        r = path.run(tmp_path, doc, other, fail=[doc],
                     custom_output_path=tmp_path).document_results[0]
        assert r.stale_output_exists is False

    def test_save_as_under_another_name_still_notes_it(self, tmp_path, path):
        doc = _pdf(tmp_path / "report.pdf")
        out = tmp_path / path.folder
        path.run(tmp_path, doc)
        r = path.run(tmp_path, doc, custom_output_path=out,
                     custom_output_filename="final").document_results[0]
        assert r.success and r.earlier_output_name == f"report{path.suffix}"


def test_a_file_named_only_after_the_student(tmp_path):
    """Its de-identified copy is 'Student document', not 'document'."""
    doc = _pdf(tmp_path / f"{NAME}.pdf")
    _Deidentify.run(tmp_path, doc)
    r = _Deidentify.run(tmp_path, doc, fail=[doc]).document_results[0]
    assert "Student document_deidentified.txt" in r.stale_output_warning
