"""
One document must never sink a redaction run, and a run must never replace or
lose a file without saying so.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

import fitz
import pytest

from src.core.logger import RedactionLogger
from src.core.pii_detector import PIIMatch
from src.services import redaction_service as rs_module
from src.services.redaction_service import RedactionRequest, RedactionService


def _pdf(path, text="Joe Bloggs attended."):
    doc = fitz.open()
    doc.new_page().insert_text((72, 100), text, fontsize=12)
    doc.save(str(path))
    doc.close()
    return path


def _match():
    return PIIMatch(text="Joe", category="Student name", confidence=0.95,
                    page_num=1, line_num=1, context="")


def _request(folder, docs, **kw):
    data = {"matches": [_match()], "text_data": {"ocr_pages": []}}
    return RedactionRequest(
        folder_path=folder, student_name="Joe Bloggs", documents=docs,
        detected_pii={d: data for d in docs},
        user_selections={f"{d}_0": True for d in docs}, **kw)


def _service(ocr=lambda p, t: (True, [])):
    """The slow OCR checks stubbed out; the text check is real."""
    service = RedactionService()
    service._redactor.verify_redaction_ocr = ocr
    service._redactor.verify_no_hidden_residue = lambda p, t: (True, [])
    return service


def _names(folder):
    return sorted(p.name for p in folder.iterdir())


class TestLongNames:

    @pytest.mark.parametrize("ok", [True, False])
    def test_a_long_name_among_others(self, tmp_path, ok):
        docs = [_pdf(tmp_path / f"{n}.pdf") for n in ("aaa", "b" * 225, "ccc")]
        service = _service(lambda p, t: (ok, [] if ok else ["x"]))
        results = service.execute(_request(tmp_path, docs))
        assert [r.success for r in results.document_results] == [ok] * 3
        assert [r.error_message for r in results.document_results] == [None] * 3
        assert results.log_path
        assert len(_names(results.redacted_folder)) == 3

    def test_long_names_that_start_alike_stay_apart(self, tmp_path):
        docs = [_pdf(tmp_path / f"{'b' * 224}{c}.pdf") for c in "xyz"]
        results = _service().execute(_request(tmp_path, docs))
        assert all(r.success for r in results.document_results)
        assert len({r.output_path.name for r in results.document_results}) == 3

    def test_the_short_name_is_the_same_every_time(self, tmp_path):
        doc = _pdf(tmp_path / f"{'b' * 240}.pdf")
        first, again = (_service().execute(_request(tmp_path, [doc], folder_action="overwrite"))
                        .document_results[0].output_path for _ in range(2))
        assert first == again
        third = _service().execute(_request(tmp_path, [doc])).document_results[0]
        assert third.earlier_output_names == [first.name]

    def test_accented_names_are_measured_in_bytes(self, tmp_path):
        doc = _pdf(tmp_path / f"{'\u00eb' * 124}.pdf")
        r = _service().execute(_request(tmp_path, [doc])).document_results[0]
        assert r.success, r.error_message

    def test_a_long_name_the_user_chose_is_kept(self, tmp_path):
        doc, chosen = _pdf(tmp_path / "a.pdf"), "c" * 240 + ".pdf"
        r = _service().execute(_request(
            tmp_path, [doc], custom_output_filename=chosen)).document_results[0]
        assert r.success, r.error_message
        assert r.output_path.name == chosen

    def test_ordinary_names_are_untouched(self, tmp_path):
        assert rs_module._fit_stem("Report 1", tmp_path) == "Report 1"

    def test_windows_counts_the_whole_path(self, tmp_path):
        folder = tmp_path / ("f" * 40)
        stem = rs_module._fit_stem("b" * 200, folder, whole_path=True)
        longest = folder / f"{stem}_99_redacted.CHECKING_9.UNVERIFIED.pdf"
        assert len(str(longest)) <= 259 or len(stem) <= 20
        assert rs_module._fit_stem("b" * 200, folder, whole_path=False) == "b" * 200


class TestOneDocumentCannotSinkTheRun:

    @pytest.mark.parametrize("where", ["redact_pdf", "_verify", "_quarantine_path"])
    def test_the_others_are_done_and_the_log_is_kept(self, tmp_path, monkeypatch, where):
        docs = [_pdf(tmp_path / f"{n}.pdf") for n in ("one", "zwei", "three")]
        service = _service()
        owner = service._redactor if where == "redact_pdf" else service
        real = getattr(owner, where)

        def boom(path, *args, **kwargs):
            if path.name.startswith("zwei"):
                raise KeyError("a secret path")
            return real(path, *args, **kwargs)
        monkeypatch.setattr(owner, where, boom)

        results = service.execute(_request(tmp_path, docs))
        assert [r.success for r in results.document_results] == [True, False, True]
        bad = results.document_results[1]
        assert bad.source_path == docs[1] and bad.output_path is None
        assert "could not be processed" in bad.error_message
        assert "secret" not in bad.error_message
        assert "KeyError" in results.log_content and "secret" not in results.log_content
        assert results.log_path
        assert _names(results.redacted_folder) == ["one_redacted.pdf", "three_redacted.pdf"]


class TestNothingIsReplacedUnasked:

    def _service_where_a_file_appears(self, name):
        def appears(path, texts):
            _pdf(path.parent / name, "someone else's file")
            return True, []
        return _service(appears)

    def _is_theirs(self, path):
        with fitz.open(str(path)) as doc:
            return "someone else" in doc[0].get_text()

    def test_a_file_that_appears_during_the_run_is_kept(self, tmp_path):
        doc = _pdf(tmp_path / "report.pdf")
        results = self._service_where_a_file_appears("report_redacted.pdf").execute(
            _request(tmp_path, [doc]))
        r = results.document_results[0]
        assert r.success and r.output_path.name == "report_2_redacted.pdf"
        assert self._is_theirs(results.redacted_folder / "report_redacted.pdf")
        assert "report_2_redacted.pdf" in r.output_name_note
        assert "report_2_redacted.pdf" in results.log_content
        assert _names(results.redacted_folder) == [
            "report_2_redacted.pdf", "report_redacted.pdf"]

    def test_the_same_for_a_name_the_user_chose(self, tmp_path):
        doc = _pdf(tmp_path / "report.pdf")
        r = self._service_where_a_file_appears("Final.pdf").execute(_request(
            tmp_path, [doc], custom_output_filename="Final.pdf")).document_results[0]
        assert r.success and r.output_path.name == "Final_2.pdf"
        assert self._is_theirs(r.output_path.with_name("Final.pdf"))
        assert r.output_name_note

    def test_no_note_normally(self, tmp_path):
        r = _service().execute(_request(
            tmp_path, [_pdf(tmp_path / "report.pdf")])).document_results[0]
        assert r.success and r.output_name_note is None


LEFT = "older_redacted.CHECKING.UNVERIFIED.pdf"


class TestLeftovers:

    @pytest.mark.parametrize("name", ["report.pdf", "older.pdf"])
    def test_an_unchecked_file_from_before_is_reported_and_kept(self, tmp_path, name):
        """Also when this run would have used that very name."""
        out = tmp_path / "redacted"
        out.mkdir()
        before = _pdf(out / LEFT).read_bytes()
        results = _service().execute(_request(tmp_path, [_pdf(tmp_path / name)]))
        assert results.document_results[0].success
        assert results.leftover_unverified_files == [LEFT]
        assert (out / LEFT).read_bytes() == before

    def test_none_normally(self, tmp_path):
        results = _service().execute(_request(tmp_path, [_pdf(tmp_path / "report.pdf")]))
        assert results.leftover_unverified_files == []


@pytest.mark.parametrize("error", [PermissionError("no"), ValueError("no")])
def test_a_log_that_cannot_be_saved_is_said(tmp_path, monkeypatch, error):
    def refuse(self, *args):
        raise error
    monkeypatch.setattr(RedactionLogger, "save_log", refuse)
    results = _service().execute(_request(tmp_path, [_pdf(tmp_path / "report.pdf")]))
    assert results.document_results[0].success
    assert results.log_path is None and results.log_content
    assert "could not be saved" in results.log_warning


def test_no_log_warning_normally(tmp_path):
    results = _service().execute(_request(tmp_path, [_pdf(tmp_path / "report.pdf")]))
    assert results.log_path and results.log_warning is None


def test_the_new_fields_reach_the_screens(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from backend import main

    def refuse(self):
        raise PermissionError
    monkeypatch.setattr(RedactionLogger, "save_log", refuse)
    (tmp_path / "redacted").mkdir()
    _pdf(tmp_path / "redacted" / LEFT)
    doc = _pdf(tmp_path / "report.pdf")
    monkeypatch.setitem(main._detection_cache, str(doc), {
        "matches": [_match()], "text_data": {"pages": {}, "ocr_pages": []}})
    body = TestClient(main.app).post("/api/redact", json={
        "folder_path": str(tmp_path), "student_name": "Joe Bloggs",
        "documents": [str(doc)], "selected_keys": [f"{doc}_0"]}).json()
    assert body["log_warning"]
    assert body["leftover_unverified_files"] == [LEFT]
    assert body["document_results"][0]["output_name_note"] is None
