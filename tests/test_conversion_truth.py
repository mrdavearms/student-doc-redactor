"""
The conversion step says what really happened to every entry in the folder:
why a PDF could not be opened, and which files were not looked at.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

from unittest.mock import patch

import fitz
import pytest

from document_converter import DocumentConverter
from src.services.conversion_service import ConversionService


def _pdf(path, **save):
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "Billy Bob")
    doc.save(str(path), **save)
    doc.close()
    return path


def _locked(path):
    return _pdf(path, encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="o", user_pw="u")


def _not_a_pdf(path):
    path.write_bytes(b"this was never a pdf")
    return path


def _empty(path):
    path.write_bytes(b"")
    return path


def _cut_short(path):
    _pdf(path)
    path.write_bytes(path.read_bytes()[:60])
    return path


def _picture(path):
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 20, 20))
    path.write_bytes(pix.tobytes("png"))
    return path


class TestRealCause:

    @pytest.mark.parametrize("make", [_not_a_pdf, _empty, _cut_short, _picture])
    @pytest.mark.parametrize("mode", ["folder", "file"])
    def test_a_damaged_pdf_is_not_called_password_protected(self, tmp_path, make, mode):
        pdf = make(tmp_path / "bad.pdf")
        service = ConversionService()
        results = service.process_folder(tmp_path) if mode == "folder" else service.process_file(pdf)
        assert results.password_protected == []
        assert results.pdf_files == []
        assert results.flagged_count == 1
        path, reason = results.failed_conversions[0]
        assert path == pdf
        assert "damaged" in reason
        assert str(tmp_path) not in reason   # paths hold student names

    @pytest.mark.parametrize("mode", ["folder", "file"])
    def test_a_locked_pdf_still_is(self, tmp_path, mode):
        pdf = _locked(tmp_path / "locked.pdf")
        service = ConversionService()
        results = service.process_folder(tmp_path) if mode == "folder" else service.process_file(pdf)
        assert results.password_protected == [pdf]
        assert results.failed_conversions == []

    def test_a_file_the_system_will_not_open_is_neither(self, tmp_path):
        pdf = _pdf(tmp_path / "a.pdf")
        with patch("document_converter.fitz.open", side_effect=PermissionError("denied")):
            raw = DocumentConverter().process_folder(tmp_path)
        assert raw["password_protected"] == []
        assert raw["failed_conversions"][0][0] == pdf
        assert "damaged" not in raw["failed_conversions"][0][1]

    @pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="POSIX permissions")
    def test_a_file_without_read_permission_is_not_called_damaged(self, tmp_path):
        pdf = _pdf(tmp_path / "a.pdf")
        pdf.chmod(0)
        try:
            status, message = DocumentConverter().check_pdf(pdf)
        finally:
            pdf.chmod(0o600)
        assert status == "unreadable"
        assert "could not be opened" in message


class TestSkippedFiles:

    def test_everything_not_looked_at_is_listed_with_a_reason(self, tmp_path):
        _pdf(tmp_path / "report.pdf")
        (tmp_path / "notes.txt").write_text("x")
        (tmp_path / "photo.JPG").write_bytes(b"x")
        (tmp_path / "no extension").write_bytes(b"x")
        (tmp_path / "~$Report.docx").write_bytes(b"x")
        (tmp_path / ".DS_Store").write_bytes(b"x")
        (tmp_path / "Thumbs.db").write_bytes(b"x")
        (tmp_path / "Term 2").mkdir()
        (tmp_path / ".hidden").mkdir()

        raw = DocumentConverter().process_folder(tmp_path)

        assert raw["skipped_files"] == [
            {"name": ".DS_Store", "reason": "hidden_or_lock"},
            {"name": ".hidden", "reason": "hidden_or_lock"},
            {"name": "Term 2", "reason": "subfolder"},
            {"name": "Thumbs.db", "reason": "hidden_or_lock"},
            {"name": "no extension", "reason": "unsupported_type"},
            {"name": "notes.txt", "reason": "unsupported_type"},
            {"name": "photo.JPG", "reason": "unsupported_type"},
            {"name": "~$Report.docx", "reason": "hidden_or_lock"},
        ]
        assert [p.name for p in raw["pdf_files"]] == ["report.pdf"]

    def test_nothing_is_both_processed_and_skipped(self, tmp_path):
        """A dot-file PDF has always been processed; it must not be listed too."""
        _pdf(tmp_path / ".hidden report.pdf")
        raw = DocumentConverter().process_folder(tmp_path)
        assert len(raw["pdf_files"]) == 1
        assert raw["skipped_files"] == []

    def test_the_service_and_the_api_pass_the_list_on(self, tmp_path):
        from fastapi.testclient import TestClient
        from backend.main import app
        _pdf(tmp_path / "report.pdf")
        (tmp_path / "notes.txt").write_text("x")
        expected = [{"name": "notes.txt", "reason": "unsupported_type"}]
        results = ConversionService().process_folder(tmp_path)
        assert results.skipped_files == expected
        assert results.total_files == 1   # skipped files are not in the counts
        client = TestClient(app)
        r = client.post("/api/folder/process", json={"folder_path": str(tmp_path)})
        assert r.json()["skipped_files"] == expected
        r = client.post("/api/file/process", json={"file_path": str(tmp_path / "report.pdf")})
        assert r.json()["skipped_files"] == []

    def test_one_file_mode_has_the_key_too(self, tmp_path):
        raw = DocumentConverter().process_file(_pdf(tmp_path / "a.pdf"))
        assert raw["skipped_files"] == []
