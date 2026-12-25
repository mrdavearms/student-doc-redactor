"""
One run at a time, its progress, and what a run tells the audit logs about the
files it never got to.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

import threading
from pathlib import Path

import fitz
import pytest
from fastapi.testclient import TestClient

import backend.main as main
from backend.main import app
from src.core.pii_detector import PIIMatch
from src.services.deidentification_service import DeidentificationService
from src.services.redaction_service import RedactionService

client = TestClient(app)
ROUTES = ["/api/redact", "/api/deidentify"]
SERVICE = {"/api/redact": RedactionService, "/api/deidentify": DeidentificationService}
TEXT = "Joe Bloggs attended today."


def _pdf(path, pages=1, **save):
    doc = fitz.open()
    for _ in range(pages):
        doc.new_page().insert_text((72, 100), TEXT)
    doc.save(str(path), **save)
    doc.close()
    return path


def _seed(*docs, pages=1, **text_data):
    main._detection_cache.clear()
    for d in docs:
        main._detection_cache[str(d)] = {
            "matches": [PIIMatch(text="Joe Bloggs", category="Student name", confidence=0.95,
                                 page_num=1, line_num=1, context="")],
            "text_data": {"pages": {n: {"text": TEXT, "method": "native"} for n in range(1, pages + 1)},
                          "ocr_pages": [], **text_data}}


def _run(route, folder, *docs, **kw):
    return client.post(route, json={
        "folder_path": str(folder), "student_name": "Joe Bloggs",
        "documents": [str(d) for d in docs],
        "selected_keys": [f"{d}_0" for d in docs], **kw})


def _progress():
    r = client.get("/api/run/progress")
    assert r.status_code == 200
    return r.json()


IDLE = {"running": False, "phase": "idle", "document_index": 0,
        "document_count": 0, "page": None, "page_count": None}


class TestOneRunAtATime:

    @pytest.mark.parametrize("second", ROUTES)
    @pytest.mark.parametrize("first", ROUTES)
    def test_a_second_run_gets_409_and_does_not_disturb_the_first(
            self, tmp_path, monkeypatch, first, second):
        doc = _pdf(tmp_path / "report.pdf")
        _seed(doc)
        started, finish = threading.Event(), threading.Event()
        real = SERVICE[first].execute

        def slow(self, request, **kw):
            started.set()
            assert finish.wait(30)
            return real(self, request, **kw)

        monkeypatch.setattr(SERVICE[first], "execute", slow)
        answer = {}
        t = threading.Thread(target=lambda: answer.update(r=_run(first, tmp_path, doc)))
        t.start()
        try:
            assert started.wait(30)
            client.post("/api/redact/cancel")
            r = _run(second, tmp_path, doc)
            assert r.status_code == 409
            assert r.json() == {"detail": "run_in_progress"}
            assert _progress()["running"] is True
            assert client.post("/api/cleanup", json={
                "output_folder": str(tmp_path), "file_paths": []}).status_code == 409
        finally:
            finish.set()
            t.join(30)
        assert answer["r"].status_code == 200
        # The refused run must not have cleared the first run's cancel.
        assert answer["r"].json()["cancelled"] is True
        monkeypatch.undo()
        _seed(doc)
        assert _run(second, tmp_path, doc).status_code == 200

    @pytest.mark.parametrize("route", ROUTES)
    def test_the_lock_is_released_after_a_crash_and_a_refusal(self, tmp_path, monkeypatch, route):
        doc = _pdf(tmp_path / "report.pdf")
        _seed(doc)

        def crash(self, request, **kw):
            raise RuntimeError("boom")

        with monkeypatch.context() as m:
            m.setattr(SERVICE[route], "execute", crash)
            assert _run(route, tmp_path, doc).status_code == 500
        assert _progress() == IDLE
        assert _run(route, tmp_path, tmp_path / "not detected.pdf").status_code == 400
        assert _progress() == IDLE
        assert _run(route, tmp_path, doc).status_code == 200


class TestNothingDisturbsARun:
    """Each of these drops or replaces something the run is still reading."""

    @pytest.fixture
    def busy(self, tmp_path):
        """A prepared document, with a run holding the lock."""
        doc = _pdf(tmp_path / "report.pdf")
        client.post("/api/folder/process", json={"folder_path": str(tmp_path)})
        _seed(doc)
        with main._run_state.run(1):
            yield doc

    def _calls(self, doc):
        names = {"student_name": "Joe Bloggs"}
        return {
            "/api/folder/process": {"folder_path": str(doc.parent)},
            "/api/file/process": {"file_path": str(doc)},
            "/api/pii/detect": {"pdf_paths": [str(doc)], **names},
            "/api/text/detect": {"text": TEXT, **names},
            "/api/pii/manual": {"doc_path": str(doc), "text": "Joe", "page_num": 1},
        }

    @pytest.mark.parametrize("route", [
        "/api/folder/process", "/api/file/process", "/api/pii/detect", "/api/text/detect",
        "/api/pii/manual"])
    def test_it_is_refused_while_a_run_is_going(self, busy, monkeypatch, route):
        converted = []
        monkeypatch.setattr(main, "clear_conversions", lambda: converted.append(1))
        for name in ("process_folder", "process_file"):
            monkeypatch.setattr(main.ConversionService, name,
                                lambda self, p: converted.append(1))
        cached = main._detection_cache[str(busy)]
        prepared, generation = main._conversion_unprocessed, main._detection_generation
        r = client.post(route, json=self._calls(busy)[route])
        assert r.status_code == 409
        assert r.json() == {"detail": "run_in_progress"}
        assert converted == []
        assert main._detection_cache == {str(busy): cached} and len(cached["matches"]) == 1
        assert main._conversion_unprocessed is prepared
        assert main._detection_generation == generation

    @pytest.mark.parametrize("method, route, body", [
        ("GET", "/api/run/progress", None),
        ("GET", "/api/health", None),
        ("POST", "/api/redact/cancel", None),
        ("POST", "/api/cleanup/list", {"output_path": "."}),
        ("POST", "/api/text/discard", None),
    ])
    def test_what_does_not_touch_the_run_still_answers(self, busy, method, route, body):
        cached = dict(main._detection_cache)
        assert client.request(method, route, json=body).status_code == 200
        assert main._detection_cache == cached

    def test_cleaning_pasted_text_still_answers(self, busy):
        """It reads the pasted text's own entry and changes nothing."""
        main._detection_cache[main.PASTE_KEY] = {
            "matches": [], "text_data": {"pages": {1: {"text": TEXT}}, "ocr_pages": []}}
        cached = dict(main._detection_cache)
        r = client.post("/api/text/clean", json={
            "mode": "blackout", "student_name": "Joe Bloggs", "selected_keys": []})
        assert r.status_code == 200
        assert main._detection_cache == cached

    def test_a_preview_still_answers(self, busy):
        main._allow_preview(busy)
        assert client.post("/api/preview", json={
            "pdf_path": str(busy), "page_num": 0}).status_code == 200

    def test_a_scan_that_ends_during_a_run_leaves_the_cache_alone(self, tmp_path, monkeypatch):
        """Started before the run, so it was not refused at the door."""
        doc = _pdf(tmp_path / "report.pdf")
        _seed(doc)
        cached = main._detection_cache[str(doc)]
        from src.services.detection_service import DetectionResults, DetectionService
        run = main._run_state.run(1)

        def slow(self, paths):
            run.__enter__()
            return DetectionResults()
        monkeypatch.setattr(DetectionService, "detect_all", slow)
        try:
            r = client.post("/api/pii/detect", json={
                "pdf_paths": [str(doc)], "student_name": "Joe Bloggs"})
        finally:
            run.__exit__(None, None, None)
        assert r.status_code == 409 and r.json() == {"detail": "run_in_progress"}
        assert main._detection_cache == {str(doc): cached}

    @pytest.mark.parametrize("route", ROUTES)
    def test_a_run_does_not_start_while_files_are_being_converted(
            self, tmp_path, monkeypatch, route):
        """The conversion has already dropped the copies the run would read."""
        doc = _pdf(tmp_path / "report.pdf")
        _seed(doc)
        answers = []
        real = main.ConversionService.process_folder

        def slow(self, folder):
            answers.append(_run(route, tmp_path, doc))
            return real(self, folder)
        monkeypatch.setattr(main.ConversionService, "process_folder", slow)
        r = client.post("/api/folder/process", json={"folder_path": str(tmp_path)})
        assert r.status_code == 200
        assert answers[0].status_code == 409
        assert answers[0].json() == {"detail": "run_in_progress"}
        assert _progress() == IDLE
        assert _run(route, tmp_path, doc).status_code == 200


class TestStartingOverDuringARun:
    """
    The run still reads the text and the converted copies, so they cannot go
    at once. They must go when it ends, whether or not the app asks again.
    """

    @pytest.fixture
    def folder(self, tmp_path, monkeypatch):
        """A prepared folder, with a stand-in for a converted Word file."""
        monkeypatch.setattr(main, "_processable", set())
        doc = _pdf(tmp_path / "report.pdf")
        client.post("/api/folder/process", json={"folder_path": str(tmp_path)})
        _seed(doc)
        main._allow_preview(doc)
        main._detection_unprocessed = [(doc, "x")]
        return doc

    @pytest.fixture
    def conversions(self, monkeypatch):
        """Whether a run was still going at each purge."""
        purged = []
        monkeypatch.setattr(main, "clear_conversions",
                            lambda: purged.append(main._run_state.running))
        return purged

    def _discard_during(self, monkeypatch, route, then=lambda: None):
        real, answers = SERVICE[route].execute, []

        def execute(self, request, **kw):
            answers.append(client.post("/api/detection/discard"))
            # Still there: the run is reading it.
            assert main._detection_cache and main._processable
            then()
            return real(self, request, **kw)
        monkeypatch.setattr(SERVICE[route], "execute", execute)
        return answers

    def _assert_purged(self, conversions):
        assert main._detection_cache == {}
        assert main._previewable == set() and main._processable == set()
        assert main._conversion_unprocessed is None and main._detection_unprocessed == []
        assert conversions == [True]    # once, before anything new could start

    @pytest.mark.parametrize("route", ROUTES)
    def test_everything_goes_when_the_run_ends(self, folder, conversions, monkeypatch, route):
        answers = self._discard_during(monkeypatch, route)
        r = _run(route, folder.parent, folder)
        assert r.status_code == 200 and r.json()["document_results"][0]["success"]
        assert answers[0].status_code == 200
        assert answers[0].json() == {"discarded": 0, "pending": True}
        self._assert_purged(conversions)
        assert not main._run_state.wrote(r.json()["document_results"][0]["output_path"])
        assert _progress() == IDLE

    @pytest.mark.parametrize("route", ROUTES)
    def test_a_run_that_crashes_purges_too(self, folder, conversions, monkeypatch, route):
        def crash():
            raise RuntimeError("boom")
        self._discard_during(monkeypatch, route, then=crash)
        assert _run(route, folder.parent, folder).status_code == 500
        self._assert_purged(conversions)
        assert _progress() == IDLE

    @pytest.mark.parametrize("route", ROUTES)
    def test_a_cancelled_run_purges_too(self, folder, conversions, monkeypatch, route):
        self._discard_during(
            monkeypatch, route, then=lambda: client.post("/api/redact/cancel"))
        assert _run(route, folder.parent, folder).json()["cancelled"] is True
        self._assert_purged(conversions)

    def test_a_purge_that_fails_does_not_hold_the_lock(self, folder, monkeypatch):
        def broken():
            raise OSError("in use")
        monkeypatch.setattr(main, "clear_conversions", broken)
        self._discard_during(monkeypatch, "/api/redact")
        assert _run("/api/redact", folder.parent, folder).status_code == 200
        assert main._detection_cache == {}
        assert _progress() == IDLE

    def test_the_next_session_is_left_alone(self, folder, conversions, monkeypatch):
        self._discard_during(monkeypatch, "/api/redact")
        _run("/api/redact", folder.parent, folder)
        monkeypatch.undo()
        assert client.post("/api/folder/process", json={
            "folder_path": str(folder.parent)}).status_code == 200
        prepared = main._conversion_unprocessed
        _seed(folder)
        r = _run("/api/redact", folder.parent, folder)
        assert r.status_code == 200
        # The old request was used up by the first run.
        assert str(folder) in main._detection_cache
        assert main._conversion_unprocessed is prepared is not None

    def test_a_scan_already_going_cannot_bring_the_old_text_back(
            self, folder, conversions, monkeypatch):
        """Scan, then a run, then start over; the scan ends last."""
        generation = main._begin_detection()
        self._discard_during(monkeypatch, "/api/redact")
        _run("/api/redact", folder.parent, folder)
        assert main._publish_detection(generation, {str(folder): {"matches": []}}) is False
        assert main._detection_cache == {}


class TestProgress:

    def _record(self, monkeypatch):
        seen = []
        real = main._run_state.report

        def report(*args):
            real(*args)
            seen.append(_progress())
        monkeypatch.setattr(main._run_state, "report", report)
        return seen

    def test_idle(self):
        assert _progress() == IDLE

    def test_redact_reports_each_document_and_phase(self, tmp_path, monkeypatch):
        seen = self._record(monkeypatch)
        docs = [_pdf(tmp_path / "a.pdf", pages=3), _pdf(tmp_path / "b.pdf", pages=3)]
        _seed(*docs, pages=3)
        assert _run("/api/redact", tmp_path, *docs).status_code == 200
        # Each phase starts with no page, because none is known yet, and then
        # reports real ones. "checking" goes over the pages twice: once as
        # drawn, once for what a drawing cannot show.
        pages = [(1, 3), (2, 3), (3, 3)]
        assert [(p["phase"], p["document_index"], p["page"], p["page_count"]) for p in seen] == [
            (phase, doc, *page) for doc in (1, 2)
            for phase, reported in (("redacting", pages), ("checking", pages * 2))
            for page in [(None, None)] + reported]
        assert all(p["running"] and p["document_count"] == 2 for p in seen)
        assert _progress() == IDLE

    def test_deidentify_reports_real_pages(self, tmp_path, monkeypatch):
        seen = self._record(monkeypatch)
        doc = _pdf(tmp_path / "a.pdf", pages=3)
        _seed(doc, pages=3)
        assert _run("/api/deidentify", tmp_path, doc).status_code == 200
        assert [(p["phase"], p["page"], p["page_count"]) for p in seen] == [
            ("deidentifying", 1, 3), ("deidentifying", 2, 3), ("deidentifying", 3, 3),
            ("checking", None, None)]

    def test_it_needs_the_token(self, monkeypatch):
        monkeypatch.setenv("REDACTION_API_TOKEN", "sekrit-token")
        assert client.get("/api/run/progress").status_code == 401


class TestUnreadPagesReachTheScreen:

    def test_detection_does_not_call_an_unread_document_clean(self, tmp_path, monkeypatch):
        doc = _pdf(tmp_path / "scan.pdf")
        from src.services.detection_service import DetectionResults, DocumentPII, DetectionService
        monkeypatch.setattr(DetectionService, "detect_all", lambda self, paths: DetectionResults(
            documents=paths, pii_by_document={paths[0]: DocumentPII(text_data={
                "pages": {}, "ocr_pages": [], "unread_pages": [4, 1], "unread_image_pages": [2]})}))
        d = client.post("/api/pii/detect", json={
            "pdf_paths": [str(doc)], "student_name": "Joe Bloggs"}).json()["documents"][0]
        assert d["matches"] == []
        assert d["unread_pages"] == [1, 2, 4]
        assert d["not_fully_checked"] is True

    @pytest.mark.parametrize("route, count", [
        ("/api/redact", "successfully_redacted"), ("/api/deidentify", "successfully_deidentified")])
    def test_a_run_says_so_per_document(self, tmp_path, route, count):
        doc = _pdf(tmp_path / "report.pdf")
        _seed(doc, unread_pages=[2])
        body = _run(route, tmp_path, doc).json()
        r = body["document_results"][0]
        assert r["success"] is True
        assert r["not_fully_checked"] is True and r["unread_pages"] == [2]
        assert body[count] == 0
        _seed(doc)
        body = _run(route, tmp_path, doc).json()
        r = body["document_results"][0]
        assert r["not_fully_checked"] is False and r["unread_pages"] == []
        assert body[count] == 1


@pytest.mark.parametrize("route", ROUTES)
def test_an_earlier_copy_reaches_the_screen(tmp_path, route):
    doc = _pdf(tmp_path / "report.pdf")
    _seed(doc)
    first = _run(route, tmp_path, doc).json()["document_results"][0]
    assert first["earlier_output_exists"] is False and first["earlier_output_name"] is None
    second = _run(route, tmp_path, doc).json()["document_results"][0]
    assert second["success"] and second["earlier_output_exists"] is True
    assert second["earlier_output_name"] == Path(first["output_path"]).name
    assert second["earlier_output_names"] == [second["earlier_output_name"]]


class TestFilesLeftOut:
    """The lists come from the engine's own memory, not from the screens."""

    def _prepare(self, folder):
        good = _pdf(folder / "report.pdf")
        _pdf(folder / "Joe Bloggs locked.pdf", encryption=fitz.PDF_ENCRYPT_AES_256,
             owner_pw="o", user_pw="u")
        (folder / "Joe Bloggs damaged.pdf").write_bytes(b"never a pdf")
        lost = _pdf(folder / "Joe Bloggs lost.pdf")
        r = client.post("/api/folder/process", json={"folder_path": str(folder)}).json()
        assert [Path(f["path"]).name for f in r["failed_conversions"]] == ["Joe Bloggs damaged.pdf"]
        assert [Path(p).name for p in r["password_protected"]] == ["Joe Bloggs locked.pdf"]
        lost.write_bytes(b"damaged since")
        d = client.post("/api/pii/detect", json={
            "pdf_paths": [str(good), str(lost)], "student_name": "Joe Bloggs"}).json()
        assert len(d["failed_documents"]) == 1
        return good

    def test_the_redact_log_lists_them(self, tmp_path):
        good = self._prepare(tmp_path)
        log = _run("/api/redact", tmp_path, good).json()["log_content"]
        assert "- Joe Bloggs damaged.pdf: NOT CHECKED: This file is damaged" in log
        assert "- Joe Bloggs locked.pdf: NOT CHECKED: Password-protected" in log
        assert "- Joe Bloggs lost.pdf: NOT CHECKED:" in log
        assert "NOT KNOWN" not in log

    def test_the_deidentify_log_lists_them_without_names_or_paths(self, tmp_path):
        good = self._prepare(tmp_path)
        log = _run("/api/deidentify", tmp_path, good).json()["log_content"]
        # A number, not even a stripped name: nobody read these files, so a name
        # in one could be anybody's. The key file says which is which.
        for number in (2, 3, 4):
            assert (f"- File {number} of 4, a PDF: NOT CHECKED: this file could not be "
                    "opened or read") in log
        for name in ("damaged", "locked", "lost"):
            assert name not in log
        assert "Joe" not in log and "Bloggs" not in log and str(tmp_path) not in log
        assert "NOT KNOWN" not in log

    @pytest.mark.parametrize("route", ROUTES)
    def test_a_lost_list_is_said_not_skipped(self, tmp_path, route):
        """As after an engine restart, or a run over some other folder."""
        doc = _pdf(tmp_path / "report.pdf")
        other = tmp_path / "other"
        other.mkdir()
        client.post("/api/detection/discard")
        _seed(doc)
        assert "NOT KNOWN: the list of files" in _run(route, tmp_path, doc).json()["log_content"]
        client.post("/api/folder/process", json={"folder_path": str(other)})
        assert "NOT KNOWN: the list of files" in _run(route, tmp_path, doc).json()["log_content"]
        client.post("/api/folder/process", json={"folder_path": str(tmp_path)})
        assert "NOT KNOWN" not in _run(route, tmp_path, doc).json()["log_content"]


class TestKeyFile:

    def test_each_run_keeps_its_own(self, tmp_path):
        doc = _pdf(tmp_path / "report.pdf")
        _seed(doc)
        bodies = [_run("/api/deidentify", tmp_path, doc).json() for _ in range(2)]
        names = [b["key_file_name"] for b in bodies]
        assert len(set(names)) == 2
        for b in bodies:
            p = Path(b["key_file_path"])
            assert p.name == b["key_file_name"] and p.parent == tmp_path
            assert "Joe Bloggs" in p.read_text(encoding="utf-8")

    def test_an_unwritable_folder_stops_the_run_before_it_starts(self, tmp_path, monkeypatch):
        import src.services.deidentification_service as ds
        doc = _pdf(tmp_path / "report.pdf")
        old = tmp_path / "deidentified" / "earlier_deidentified.txt"
        old.parent.mkdir()
        old.write_text("x")
        _seed(doc)

        def refuse(*a, **k):
            raise PermissionError(f"denied {tmp_path}")

        monkeypatch.setattr(ds.tempfile, "NamedTemporaryFile", refuse)
        r = _run("/api/deidentify", tmp_path, doc, folder_action="overwrite")
        assert r.status_code == 400
        assert r.json()["detail"].startswith("Saving failed: the name key cannot be written")
        assert str(tmp_path) not in r.json()["detail"]
        assert old.exists()


def test_the_version_has_one_source():
    from backend import API_VERSION
    assert client.get("/api/health").json()["version"] == API_VERSION == app.version
