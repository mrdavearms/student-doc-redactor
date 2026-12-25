"""
A redacted PDF earns the name "_redacted.pdf" only by passing every verifier.

It used to be saved under that name and renamed away on failure, so a crash
between the save and the last check left an unchecked file that looked safe.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

import fitz
import pytest

from backend.main import _CLEANUP_SUFFIXES
from src.core.pii_detector import PIIMatch
from src.services import redaction_service as rs_module
from src.services.redaction_service import RedactionRequest, RedactionService


class PowerCut(BaseException):
    """Not an Exception: nothing may catch it, as nothing catches a kill."""


def _pdf(path, text="Joe Bloggs attended."):
    doc = fitz.open()
    doc.new_page().insert_text((72, 100), text, fontsize=12)
    doc.save(str(path))
    doc.close()
    return path


def _request(folder, doc, **kw):
    match = PIIMatch(text="Joe", category="Student name", confidence=0.95,
                     page_num=1, line_num=1, context="")
    return RedactionRequest(
        folder_path=folder, student_name="Joe Bloggs", documents=[doc],
        detected_pii={doc: {"matches": [match], "text_data": {"ocr_pages": []}}},
        user_selections={f"{doc}_0": True}, **kw)


def _service(ocr=lambda p, t: (True, []), residue=lambda p, t: (True, [])):
    service = RedactionService()
    service._redactor.verify_redaction_ocr = ocr
    service._redactor.verify_no_hidden_residue = residue
    return service


def _raise(error):
    def verifier(path, texts):
        raise error
    return verifier


@pytest.mark.parametrize("which", ["ocr", "residue"])
def test_a_crash_during_verification_leaves_no_trusted_name(tmp_path, which):
    doc = _pdf(tmp_path / "report.pdf")
    with pytest.raises(PowerCut):
        _service(**{which: _raise(PowerCut())}).execute(_request(tmp_path, doc))
    left = [p.name for p in (tmp_path / "redacted").iterdir()]
    assert left and not any(n.endswith("_redacted.pdf") for n in left)
    # What is left can still be cleaned up from the app.
    assert all(n.endswith(_CLEANUP_SUFFIXES) for n in left)


def test_a_verifier_that_raises_quarantines_the_file(tmp_path):
    doc = _pdf(tmp_path / "report.pdf")
    results = _service(residue=_raise(ValueError("broken"))).execute(_request(tmp_path, doc))
    r = results.document_results[0]
    assert r.success is False and r.output_path is None
    assert r.verification_failures
    assert [p.name for p in results.redacted_folder.iterdir()] == ["report_redacted.UNVERIFIED.pdf"]
    assert r.quarantine_path.name == "report_redacted.UNVERIFIED.pdf"


def test_the_trusted_name_does_not_exist_while_checks_run(tmp_path):
    doc = _pdf(tmp_path / "report.pdf")
    seen = []

    def look(path, texts):
        seen.append([p.name for p in path.parent.glob("*_redacted.pdf")])
        return True, []

    results = _service(look, look).execute(_request(tmp_path, doc))
    assert seen == [[], []]
    assert [p.name for p in results.redacted_folder.iterdir()] == ["report_redacted.pdf"]
    assert results.document_results[0].output_path.exists()


def test_a_verified_file_that_cannot_be_named_is_an_error(tmp_path, monkeypatch):
    doc = _pdf(tmp_path / "report.pdf")

    def refuse(src, dst):
        raise PermissionError("open in another program")

    monkeypatch.setattr(rs_module.os, "replace", refuse)
    results = _service().execute(_request(tmp_path, doc))
    r = results.document_results[0]
    assert r.success is False and r.output_path is None and r.error_message
    assert list(results.redacted_folder.glob("*.pdf")) == []


def test_the_name_used_while_checking_never_hits_a_source_document(tmp_path):
    """Whatever the original is called, saving beside it must not replace it."""
    doc = _pdf(tmp_path / "copy.pdf")
    working = RedactionService._working_path(doc)
    doc.rename(working)
    before = working.read_bytes()
    results = _service().execute(_request(
        tmp_path, working, custom_output_path=tmp_path, custom_output_filename="copy.pdf"))
    assert working.read_bytes() == before
    assert results.document_results[0].error_message


def test_a_quarantine_never_replaces_the_source_document(tmp_path):
    """Redacting "x.UNVERIFIED.pdf" and saving as "x.pdf" beside it."""
    doc = _pdf(tmp_path / "copy.UNVERIFIED.pdf")
    before = doc.read_bytes()
    results = _service(ocr=lambda p, t: (False, ["still visible"])).execute(_request(
        tmp_path, doc, custom_output_path=tmp_path, custom_output_filename="copy.pdf"))
    assert doc.read_bytes() == before
    assert results.document_results[0].success is False


def test_another_original_in_the_run_is_never_replaced(tmp_path):
    """Two sources, one named like the other's quarantine file."""
    a = _pdf(tmp_path / "plan.pdf")
    b = _pdf(tmp_path / "plan_redacted.UNVERIFIED.pdf", "Joe Bloggs, second document.")
    before = b.read_bytes()
    match = PIIMatch(text="Joe", category="Student name", confidence=0.95,
                     page_num=1, line_num=1, context="")
    data = {"matches": [match], "text_data": {"ocr_pages": []}}
    _service(ocr=lambda p, t: (False, ["still visible"])).execute(RedactionRequest(
        folder_path=tmp_path, student_name="Joe Bloggs", documents=[a, b],
        detected_pii={a: data, b: data},
        user_selections={f"{a}_0": True, f"{b}_0": True},
        custom_output_path=tmp_path))
    assert b.read_bytes() == before


class TestAnOlderFileUnderTheTrustedName:
    """
    Save As over an existing file, then the new run fails. The older file is
    the user's, so it stays, but it must not pass for this run's result.
    """

    def _run(self, tmp_path, service, name="Final.pdf"):
        doc = _pdf(tmp_path / "report.pdf")
        out = tmp_path / "out"
        out.mkdir()
        if name:
            _pdf(out / name, "An older copy, Joe still in it.")
        before = (out / "Final.pdf").read_bytes() if name else None
        results = service.execute(_request(
            tmp_path, doc, custom_output_path=out, custom_output_filename="Final.pdf"))
        if name:
            assert (out / "Final.pdf").read_bytes() == before
        return results

    def _fails_verification(self):
        return _service(ocr=lambda p, t: (False, ["still visible"]))

    def _fails_redaction(self):
        service = _service()
        service._redactor.redact_pdf = lambda *a, **k: (False, "Error during redaction: x")
        return service

    @pytest.mark.parametrize("how", ["_fails_verification", "_fails_redaction"])
    def test_it_is_pointed_out(self, tmp_path, how):
        results = self._run(tmp_path, getattr(self, how)())
        r = results.document_results[0]
        assert r.success is False
        assert r.stale_output_exists is True
        assert "Final.pdf" in r.stale_output_warning
        assert "NOT made by this run" in r.stale_output_warning
        assert r.ocr_warnings == []        # those are about scanned pages
        assert "OLDER FILE LEFT IN PLACE" in results.log_content

    @pytest.mark.parametrize("how", ["_fails_verification", "_fails_redaction"])
    def test_nothing_is_said_when_there_is_none(self, tmp_path, how):
        results = self._run(tmp_path, getattr(self, how)(), name=None)
        r = results.document_results[0]
        assert r.stale_output_exists is False
        assert r.stale_output_warning is None

    def test_a_run_that_works_replaces_it(self, tmp_path):
        doc = _pdf(tmp_path / "report.pdf")
        _pdf(tmp_path / "Final.pdf", "older")
        results = _service().execute(_request(
            tmp_path, doc, custom_output_path=tmp_path, custom_output_filename="Final.pdf"))
        r = results.document_results[0]
        assert r.success and r.stale_output_exists is False
        with fitz.open(str(tmp_path / "Final.pdf")) as out:
            assert "older" not in out[0].get_text()

    def test_a_refused_save_points_it_out_too(self, tmp_path):
        """The quarantine name is the original, the trusted name an older file."""
        doc = _pdf(tmp_path / "copy.UNVERIFIED.pdf")
        _pdf(tmp_path / "copy.pdf", "older")
        r = _service().execute(_request(
            tmp_path, doc, custom_output_path=tmp_path,
            custom_output_filename="copy.pdf")).document_results[0]
        assert "Cannot save" in r.error_message
        assert r.stale_output_exists is True

    def test_the_original_itself_is_not_called_an_older_file(self, tmp_path):
        doc = _pdf(tmp_path / "copy.pdf")
        results = _service().execute(_request(
            tmp_path, doc, custom_output_path=tmp_path, custom_output_filename="copy.pdf"))
        r = results.document_results[0]
        assert "Cannot save" in r.error_message
        assert r.stale_output_exists is False
        assert "OLDER FILE" not in results.log_content
