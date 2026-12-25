"""redaction_log.txt names every file that was not checked, and keeps the
record of earlier runs."""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

from pathlib import Path

import fitz
import pytest

from src.core.logger import RedactionLogger
from src.services.redaction_service import RedactionRequest, RedactionService

PRIVATE = "PRIVATE: this log contains the names that were removed."


def _run(folder, **kw):
    src = folder / "report.pdf"
    if not src.exists():
        doc = fitz.open()
        doc.new_page().insert_text((72, 72), "Nothing here.")
        doc.save(str(src))
        doc.close()
    return RedactionService().execute(RedactionRequest(
        folder_path=folder, student_name="Billy Bob", documents=[src],
        detected_pii={src: {"matches": [], "text_data": {}}}, user_selections={}, **kw))


class TestFilesNeverProcessed:

    def test_they_are_in_the_log(self, tmp_path):
        results = _run(tmp_path, unprocessed_files=[
            (tmp_path / "Old plan.doc", "Conversion failed: no reason\n  given"),
            ("locked.pdf", "Password protected"),
        ])
        log = (tmp_path / "redaction_log.txt").read_text(encoding="utf-8")
        assert log == results.log_content
        assert "- Old plan.doc: NOT CHECKED: Conversion failed: no reason given" in log
        assert "- locked.pdf: NOT CHECKED: Password protected" in log
        assert "Flagged for manual review: 2" in log
        # They are not documents of this run, so its totals do not move.
        assert results.total_documents == 1

    def test_a_cancelled_run_still_lists_them(self, tmp_path):
        service_log = RedactionService().execute(RedactionRequest(
            folder_path=tmp_path, student_name="Billy Bob", documents=[tmp_path / "x.pdf"],
            detected_pii={}, user_selections={},
            unprocessed_files=[("locked.pdf", "Password protected")],
        ), should_cancel=lambda: True).log_content
        assert "locked.pdf: NOT CHECKED" in service_log


class TestSecondRunKeepsTheFirst:

    def _save(self, folder, name):
        logger = RedactionLogger(folder, "Billy Bob")
        logger.add_flagged_file(name, "x")
        return logger, logger.save_log()

    def test_both_runs_are_there_newest_first(self, tmp_path):
        self._save(tmp_path, "first.pdf")
        logger, path = self._save(tmp_path, "second.pdf")
        text = path.read_text(encoding="utf-8")
        assert path.name == "redaction_log.txt"
        assert text.startswith(PRIVATE)
        assert text.index("second.pdf") < text.index("first.pdf")
        assert text.count("END OF LOG") == 2
        assert "first.pdf" not in logger.generate_log()   # the screen shows this run only

    def test_a_log_in_another_encoding_survives_byte_for_byte(self, tmp_path):
        old = b"REDACTION LOG \xff\xfe Zo\xeb"
        (tmp_path / "redaction_log.txt").write_bytes(old)
        _, path = self._save(tmp_path, "second.pdf")
        data = path.read_bytes()
        assert data.startswith(PRIVATE.encode()) and data.endswith(old)

    def test_a_failed_save_keeps_the_old_log(self, tmp_path, monkeypatch):
        _, path = self._save(tmp_path, "first.pdf")
        before = path.read_bytes()

        def refuse(src, dst):
            raise PermissionError("locked")

        monkeypatch.setattr(os, "replace", refuse)
        with pytest.raises(OSError):
            self._save(tmp_path, "second.pdf")
        assert path.read_bytes() == before
        assert [p.name for p in tmp_path.iterdir()] == ["redaction_log.txt"]

    def test_the_deidentify_log_is_unchanged(self, tmp_path):
        """One run per file, as before (rule 43)."""
        for name in ("first", "second"):
            logger = RedactionLogger(tmp_path, "[Student]",
                                     operation="DE-IDENTIFICATION", verb="de-identified")
            logger.add_flagged_file(name, "x")
            path = logger.save_log("deidentification_log.txt")
        assert path.read_text(encoding="utf-8") == logger.generate_log()
        assert "first" not in path.read_text(encoding="utf-8")

    def _link(self, folder, target):
        try:
            (folder / "redaction_log.txt").symlink_to(target)
        except OSError:
            pytest.skip("this account may not create symlinks")

    def test_a_symlinked_log_is_neither_read_nor_written_through(self, tmp_path):
        other = tmp_path / "elsewhere.txt"
        other.write_text("someone else's file", encoding="utf-8")
        folder = tmp_path / "docs"
        folder.mkdir()
        self._link(folder, other)
        logger, path = self._save(folder, "second.pdf")
        assert other.read_text(encoding="utf-8") == "someone else's file"
        assert not path.is_symlink()
        assert path.read_text(encoding="utf-8") == logger.generate_log()

    def test_a_dangling_symlink_does_not_create_its_target(self, tmp_path):
        folder = tmp_path / "docs"
        folder.mkdir()
        self._link(folder, tmp_path / "missing.txt")
        _, path = self._save(folder, "second.pdf")
        assert not (tmp_path / "missing.txt").exists()
        assert path.is_file() and not path.is_symlink()

    @pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
    def test_a_refused_permission_copy_does_not_lose_the_log(self, tmp_path, monkeypatch):
        """Some network shares refuse chmod; that alone must not matter."""
        _run(tmp_path)
        def refuse(*a, **k):
            raise PermissionError(1, "Operation not permitted")
        monkeypatch.setattr(os, "chmod", refuse)
        results = _run(tmp_path)
        assert results.log_path is not None
        assert (tmp_path / "redaction_log.txt").read_text(encoding="utf-8").count("END OF LOG") == 2

    @pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
    @pytest.mark.parametrize("mode", [0o600, 0o640])
    def test_the_logs_permissions_are_kept(self, tmp_path, mode):
        _, path = self._save(tmp_path, "first.pdf")
        path.chmod(mode)
        self._save(tmp_path, "second.pdf")
        assert path.stat().st_mode & 0o777 == mode

    @pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
    def test_the_file_being_written_is_private_and_not_guessable(self, tmp_path, monkeypatch):
        _, path = self._save(tmp_path, "first.pdf")
        path.chmod(0o600)
        seen = []
        real = os.replace

        def look(src, dst):
            seen.append((os.path.basename(src), os.stat(src).st_mode & 0o777))
            real(src, dst)

        monkeypatch.setattr(os, "replace", look)
        self._save(tmp_path, "second.pdf")
        self._save(tmp_path, "third.pdf")
        assert [m for _, m in seen] == [0o600, 0o600]
        assert seen[0][0] != seen[1][0]

    LOGS = [("REDACTION", "redaction_log.txt"),
            ("DE-IDENTIFICATION", "deidentification_log.txt")]

    @pytest.mark.parametrize("operation, filename", LOGS)
    def test_no_log_is_ever_written_through_a_link(self, tmp_path, operation, filename):
        other = tmp_path / "elsewhere.txt"
        other.write_text("someone else's file", encoding="utf-8")
        folder = tmp_path / "docs"
        folder.mkdir()
        try:
            (folder / filename).symlink_to(other)
        except OSError:
            pytest.skip("this account may not create symlinks")
        logger = RedactionLogger(folder, "[Student]", operation=operation)
        path = logger.save_log(filename)
        assert other.read_text(encoding="utf-8") == "someone else's file"
        assert path.is_file() and not path.is_symlink()
        assert path.read_text(encoding="utf-8") == logger.generate_log()

    @pytest.mark.parametrize("operation, filename", LOGS)
    def test_a_first_log_has_the_bytes_a_text_file_would(self, tmp_path, operation, filename):
        logger = RedactionLogger(tmp_path, "Zo\u00eb", operation=operation)
        logger.add_flagged_file("a.pdf", "x")
        path = logger.save_log(filename)
        plain = tmp_path / "plain.txt"
        with open(plain, "w", encoding="utf-8") as f:
            f.write(logger.generate_log())
        assert path.read_bytes() == plain.read_bytes()
