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
