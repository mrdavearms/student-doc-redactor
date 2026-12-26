"""Tests for /api/cleanup/list and /api/cleanup endpoints."""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from backend.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def _files_count_as_the_last_runs(request, monkeypatch):
    """These tests make their files by hand and check the folder and name
    rules. TestOnlyTheLastRunsFiles checks the run rule with real runs."""
    if request.node.get_closest_marker("strict_cleanup"):
        return
    import backend.main as main
    monkeypatch.setattr(main, "_written_by_last_run", lambda path: True)


class TestCleanupList:
    def test_returns_redacted_pdfs(self, tmp_path):
        (tmp_path / "doc_redacted.pdf").write_bytes(b"fake")
        (tmp_path / "other.pdf").write_bytes(b"fake")
        r = client.post("/api/cleanup/list", json={"output_path": str(tmp_path)})
        assert r.status_code == 200
        files = r.json()["files"]
        assert any("doc_redacted.pdf" in f for f in files)
        assert not any("other.pdf" in f for f in files)

    def test_returns_unverified_pdfs(self, tmp_path):
        (tmp_path / "doc.UNVERIFIED.pdf").write_bytes(b"fake")
        r = client.post("/api/cleanup/list", json={"output_path": str(tmp_path)})
        assert r.status_code == 200
        assert any("UNVERIFIED.pdf" in f for f in r.json()["files"])

    def test_returns_empty_for_nonexistent_folder(self):
        r = client.post("/api/cleanup/list", json={"output_path": "/nonexistent/path/xyz_abc"})
        assert r.status_code == 200
        assert r.json()["files"] == []

    def test_ignores_non_matching_pdfs(self, tmp_path):
        (tmp_path / "report.pdf").write_bytes(b"fake")
        (tmp_path / "original.pdf").write_bytes(b"fake")
        r = client.post("/api/cleanup/list", json={"output_path": str(tmp_path)})
        assert r.status_code == 200
        assert r.json()["files"] == []

    def test_returns_both_patterns_together(self, tmp_path):
        (tmp_path / "a_redacted.pdf").write_bytes(b"fake")
        (tmp_path / "b.UNVERIFIED.pdf").write_bytes(b"fake")
        (tmp_path / "c.pdf").write_bytes(b"fake")
        r = client.post("/api/cleanup/list", json={"output_path": str(tmp_path)})
        assert r.status_code == 200
        files = r.json()["files"]
        assert len(files) == 2
        assert any("a_redacted.pdf" in f for f in files)
        assert any("b.UNVERIFIED.pdf" in f for f in files)


class TestCleanup:
    def test_deletes_redacted_pdf(self, tmp_path):
        f = tmp_path / "doc_redacted.pdf"
        f.write_bytes(b"fake")
        r = client.post("/api/cleanup", json={"output_folder": str(tmp_path), "file_paths": [str(f)]})
        assert r.status_code == 200
        assert not f.exists()
        assert str(f) in r.json()["deleted"]
        assert r.json()["failed"] == []

    def test_rejects_path_outside_folder(self, tmp_path):
        sibling = tmp_path.parent / f"evil_redacted_{tmp_path.name}.pdf"
        sibling.write_bytes(b"fake")
        try:
            r = client.post("/api/cleanup", json={
                "output_folder": str(tmp_path),
                "file_paths": [str(sibling)],
            })
            assert r.status_code == 200
            assert sibling.exists()
            failed = r.json()["failed"]
            assert len(failed) == 1
            assert "outside output folder" in failed[0]["reason"]
        finally:
            sibling.unlink(missing_ok=True)

    def test_rejects_path_traversal(self, tmp_path):
        traversal = str(tmp_path / ".." / "victim_redacted.pdf")
        r = client.post("/api/cleanup", json={
            "output_folder": str(tmp_path),
            "file_paths": [traversal],
        })
        assert r.status_code == 200
        failed = r.json()["failed"]
        assert len(failed) == 1
        assert "outside output folder" in failed[0]["reason"]

    def test_rejects_non_pdf_extension(self, tmp_path):
        f = tmp_path / "data.csv"
        f.write_bytes(b"fake")
        r = client.post("/api/cleanup", json={"output_folder": str(tmp_path), "file_paths": [str(f)]})
        assert r.status_code == 200
        assert f.exists()
        assert "not a PDF" in r.json()["failed"][0]["reason"]

    def test_nonexistent_file_is_silent_noop(self, tmp_path):
        r = client.post("/api/cleanup", json={
            "output_folder": str(tmp_path),
            "file_paths": [str(tmp_path / "gone_redacted.pdf")],
        })
        assert r.status_code == 200
        assert r.json()["deleted"] == []
        assert r.json()["failed"] == []

    def test_returns_400_for_nonexistent_folder(self):
        r = client.post("/api/cleanup", json={
            "output_folder": "/nonexistent/folder_xyz_abc",
            "file_paths": [],
        })
        assert r.status_code == 400

    def test_deletes_multiple_files(self, tmp_path):
        files = [tmp_path / f"doc{i}_redacted.pdf" for i in range(3)]
        for f in files:
            f.write_bytes(b"fake")
        r = client.post("/api/cleanup", json={
            "output_folder": str(tmp_path),
            "file_paths": [str(f) for f in files],
        })
        assert r.status_code == 200
        assert len(r.json()["deleted"]) == 3
        assert all(not f.exists() for f in files)

    def test_mixed_valid_and_invalid_paths(self, tmp_path):
        good = tmp_path / "ok_redacted.pdf"
        good.write_bytes(b"fake")
        sibling = tmp_path.parent / f"bad_redacted_{tmp_path.name}.pdf"
        sibling.write_bytes(b"fake")
        try:
            r = client.post("/api/cleanup", json={
                "output_folder": str(tmp_path),
                "file_paths": [str(good), str(sibling)],
            })
            assert r.status_code == 200
            assert not good.exists()
            assert sibling.exists()
            assert len(r.json()["deleted"]) == 1
            assert len(r.json()["failed"]) == 1
        finally:
            sibling.unlink(missing_ok=True)

    def test_rejects_pdf_not_matching_output_patterns(self, tmp_path):
        """An original student PDF must never be deletable via cleanup."""
        f = tmp_path / "original student report.pdf"
        f.write_bytes(b"%PDF-1.4 fake")
        r = client.post("/api/cleanup", json={
            "output_folder": str(tmp_path), "file_paths": [str(f)],
        })
        assert r.status_code == 200
        assert f.exists()
        assert "not a redaction output file" in r.json()["failed"][0]["reason"]

    def test_deletes_redacted_pattern(self, tmp_path):
        f = tmp_path / "report_redacted.pdf"
        f.write_bytes(b"%PDF-1.4 fake")
        r = client.post("/api/cleanup", json={
            "output_folder": str(tmp_path), "file_paths": [str(f)],
        })
        assert r.status_code == 200
        assert not f.exists()

    def test_deletes_unverified_pattern(self, tmp_path):
        f = tmp_path / "report_redacted.UNVERIFIED.pdf"
        f.write_bytes(b"%PDF-1.4 fake")
        r = client.post("/api/cleanup", json={
            "output_folder": str(tmp_path), "file_paths": [str(f)],
        })
        assert r.status_code == 200
        assert not f.exists()


class TestDeidentifyOutputCleanup:
    """De-identify mode writes .txt output, so cleanup must cover it too —
    without widening the allowlist to arbitrary text files."""

    def test_lists_deidentified_text_files(self, tmp_path):
        (tmp_path / "report_deidentified.txt").write_text("x")
        (tmp_path / "report.UNVERIFIED.txt").write_text("x")
        r = client.post("/api/cleanup/list", json={"output_path": str(tmp_path)})
        names = [Path(p).name for p in r.json()["files"]]
        assert "report_deidentified.txt" in names
        assert "report.UNVERIFIED.txt" in names

    def test_deletes_deidentified_text_file(self, tmp_path):
        f = tmp_path / "report_deidentified.txt"
        f.write_text("x")
        r = client.post("/api/cleanup", json={
            "output_folder": str(tmp_path), "file_paths": [str(f)],
        })
        assert r.status_code == 200
        assert not f.exists()

    def test_rejects_unrelated_text_file(self, tmp_path):
        f = tmp_path / "my notes.txt"
        f.write_text("important")
        r = client.post("/api/cleanup", json={
            "output_folder": str(tmp_path), "file_paths": [str(f)],
        })
        assert r.status_code == 200
        assert f.exists()
        assert "not a redaction output file" in r.json()["failed"][0]["reason"]

    def test_key_file_can_never_be_deleted(self, tmp_path):
        """The key file is the one artifact that re-identifies everyone. It
        never lives in an output folder — and even if it did, cleanup must
        refuse it."""
        f = tmp_path / "DO-NOT-UPLOAD-name-key.txt"
        f.write_text("[Student] -> Billy Bob")
        r = client.post("/api/cleanup", json={
            "output_folder": str(tmp_path), "file_paths": [str(f)],
        })
        assert r.status_code == 200
        assert f.exists()

    def test_key_file_is_not_listed_for_cleanup(self, tmp_path):
        (tmp_path / "DO-NOT-UPLOAD-name-key.txt").write_text("x")
        r = client.post("/api/cleanup/list", json={"output_path": str(tmp_path)})
        assert r.json()["files"] == []

    @pytest.mark.parametrize("name", [
        "DO-NOT-UPLOAD-name-key 2026-12-25 101112.txt",
        "DO-NOT-UPLOAD-name-key 2026-12-25 101112 (2).txt",
    ])
    def test_a_dated_key_file_is_neither_listed_nor_deleted(self, tmp_path, name):
        f = tmp_path / name
        f.write_text("[Student] -> Billy Bob")
        assert client.post("/api/cleanup/list", json={"output_path": str(tmp_path)}).json()["files"] == []
        client.post("/api/cleanup", json={"output_folder": str(tmp_path), "file_paths": [str(f)]})
        assert f.exists()


@pytest.mark.strict_cleanup
class TestOnlyTheLastRunsFiles:
    """An earlier run's good output looks exactly like a cancelled run's."""

    def _seed(self, folder, names):
        import fitz
        import backend.main as main
        from src.core.pii_detector import PIIMatch
        docs = []
        for name in names:
            doc = fitz.open()
            doc.new_page().insert_text((72, 100), "Joe Bloggs attended today.")
            doc.save(str(folder / name))
            doc.close()
            docs.append(str(folder / name))
        main._detection_cache.clear()
        for d in docs:
            main._detection_cache[d] = {
                "matches": [PIIMatch(text="Joe Bloggs", category="Student name", confidence=0.95,
                                     page_num=1, line_num=1, context="")],
                "text_data": {"pages": {1: {"text": "Joe Bloggs attended today.", "method": "native"}},
                              "ocr_pages": []}}
        return docs

    def _run(self, folder, docs, route="/api/redact", **kw):
        return client.post(route, json={
            "folder_path": str(folder), "student_name": "Joe Bloggs", "documents": docs,
            "selected_keys": [f"{d}_0" for d in docs], **kw})

    def _files(self, out):
        return client.post("/api/cleanup/list", json={"output_path": str(out)}).json()["files"]

    @pytest.mark.parametrize("route, folder, ending", [
        ("/api/redact", "redacted", "_redacted.pdf"),
        ("/api/deidentify", "deidentified", "_deidentified.txt"),
    ])
    def test_an_earlier_runs_output_survives_a_cancelled_run(
            self, tmp_path, monkeypatch, route, folder, ending):
        import backend.main as main
        out = tmp_path / folder
        first = self._seed(tmp_path, ["first.pdf"])
        assert self._run(tmp_path, first, route).status_code == 200
        good = out / f"first{ending}"
        assert good.exists()

        docs = self._seed(tmp_path, ["second.pdf", "third.pdf"])
        # Cancel as the first document of this run is written.
        real = main._record_output

        def cancel_after(path):
            real(path)
            client.post("/api/redact/cancel")

        monkeypatch.setattr(main, "_record_output", cancel_after)
        body = self._run(tmp_path, docs, route).json()
        assert body["cancelled"] is True and len(body["document_results"]) == 1

        partial = out / f"second{ending}"
        assert [Path(f).name for f in self._files(out)] == [partial.name]
        r = client.post("/api/cleanup", json={
            "output_folder": str(out), "file_paths": [str(good), str(partial)]}).json()
        assert good.exists() and not partial.exists()
        assert r["failed"][0]["reason"] == "not written by the last run"

    def test_an_older_quarantined_copy_survives_too(self, tmp_path):
        docs = self._seed(tmp_path, ["report.pdf"])
        out = tmp_path / "redacted"
        out.mkdir()
        old = out / "older_redacted.UNVERIFIED.pdf"
        old.write_bytes(b"x")
        self._run(tmp_path, docs)
        client.post("/api/cleanup", json={"output_folder": str(out), "file_paths": [str(old)]})
        assert old.exists()

    def test_a_crash_while_checking_leaves_a_file_cleanup_can_remove(self, tmp_path, monkeypatch):
        from src.services.redaction_service import RedactionService

        class PowerCut(BaseException):
            """An ordinary error is caught, and its file removed, in the run."""

        def crash(self, *args):
            raise PowerCut

        monkeypatch.setattr(RedactionService, "_verify", crash)
        docs = self._seed(tmp_path, ["report.pdf"])
        with pytest.raises(BaseException) as stopped:   # may come in a group
            self._run(tmp_path, docs)
        assert "PowerCut" in repr(stopped.value)
        out = tmp_path / "redacted"
        left = out / "report_redacted.CHECKING.UNVERIFIED.pdf"
        assert left.exists()
        assert self._files(out) == [str(left)]
        client.post("/api/cleanup", json={"output_folder": str(out), "file_paths": self._files(out)})
        assert not left.exists()

    def test_an_ordinary_error_while_checking_leaves_nothing(self, tmp_path, monkeypatch):
        from src.services.redaction_service import RedactionService

        def crash(self, *args):
            raise KeyError("boom")

        monkeypatch.setattr(RedactionService, "_verify", crash)
        r = self._run(tmp_path, self._seed(tmp_path, ["report.pdf"]))
        assert r.status_code == 200
        assert r.json()["document_results"][0]["success"] is False
        assert self._files(tmp_path / "redacted") == []
        assert list((tmp_path / "redacted").iterdir()) == []

    def test_nothing_is_offered_without_a_run(self, tmp_path):
        client.post("/api/detection/discard")
        (tmp_path / "a_redacted.pdf").write_bytes(b"x")
        assert self._files(tmp_path) == []
