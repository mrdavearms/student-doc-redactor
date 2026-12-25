"""
Two preparations at once, and starting over during one. A converted copy is a
full, unredacted document: it may not reach the wrong run, nor stay behind.
"""
import os
import sys
import threading
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

import fitz
import pytest
from fastapi.testclient import TestClient

from backend import main
from src.core import document_converter as dc
from src.services.conversion_service import ConversionService

client = TestClient(main.app)


@pytest.fixture(autouse=True)
def clean(tmp_path, monkeypatch):
    root = tmp_path / "temp-root"
    root.mkdir()
    monkeypatch.setattr(dc, "_TEMP_ROOT", root)
    monkeypatch.setattr(main, "_processable", set())
    monkeypatch.setattr(main, "_conversion_unprocessed", None)
    yield
    client.post("/api/detection/discard")


@pytest.fixture
def held(monkeypatch):
    """Conversion that says where the text came from, and waits when told."""
    class Held:
        started, go = threading.Event(), threading.Event()
        converted, only = [], "A"
    held = Held()
    held.started, held.go, held.converted = threading.Event(), threading.Event(), []

    def convert(self, source, out_dir):
        out = out_dir / f"{source.stem}.pdf"
        with fitz.open() as doc:
            doc.new_page().insert_text((50, 50), f"folder {source.parent.name}")
            doc.save(str(out))
        held.converted.append(f"{source.parent.name}/{source.name}")
        if source.parent.name == held.only:
            held.started.set()
            assert held.go.wait(10)
        return True, "Conversion successful", out
    monkeypatch.setattr(dc.DocumentConverter, "convert_to_pdf", convert)
    return held


def _folder(tmp_path, name, files=("a.docx", "b.docx")):
    folder = tmp_path / name
    folder.mkdir()
    for f in files:
        (folder / f).write_bytes(b"word")
    return folder


def _prepare(folder):
    return client.post("/api/folder/process", json={"folder_path": str(folder)})


def _copies(tmp_path):
    return [p for p in (tmp_path / "temp-root").rglob("*") if p.is_file()]


def _in_background(call):
    answers = []
    thread = threading.Thread(target=lambda: answers.append(call()))
    thread.start()
    return thread, answers


def _text(path):
    with fitz.open(path) as doc:
        return doc[0].get_text().strip()


def test_a_newer_preparation_keeps_its_own_files(tmp_path, held):
    a, b = _folder(tmp_path, "A"), _folder(tmp_path, "B")
    thread, first = _in_background(lambda: _prepare(a))
    assert held.started.wait(10)
    second = _prepare(b)
    held.go.set()
    thread.join()
    assert second.status_code == 200
    files = second.json()["converted_files"]
    assert [_text(f) for f in files] == ["folder B", "folder B"]
    # The older one stopped at its next file, and says so.
    assert first[0].status_code == 409 and "newer" in first[0].json()["detail"]
    assert "A/b.docx" not in held.converted
    assert sorted(map(str, _copies(tmp_path))) == sorted(files)
    # Only the newest one's documents may be read.
    assert main._processable == {main._resolved(f) for f in files}
    assert main._conversion_unprocessed[0] == main.path_key(b)


def test_the_next_preparation_replaces_a_finished_one(tmp_path, held):
    a, b = _folder(tmp_path, "C", ("a.docx",)), _folder(tmp_path, "B", ("a.docx",))
    first = _prepare(a).json()["converted_files"]
    files = _prepare(b).json()["converted_files"]
    assert first != files and list(map(str, _copies(tmp_path))) == files


@pytest.mark.parametrize("route", ["folder", "file"])
def test_starting_over_during_a_preparation(tmp_path, held, route):
    a = _folder(tmp_path, "A")
    thread, answers = _in_background(lambda: _prepare(a) if route == "folder" else client.post(
        "/api/file/process", json={"file_path": str(a / "a.docx")}))
    assert held.started.wait(10)
    assert client.post("/api/detection/discard").status_code == 200
    held.go.set()
    thread.join()
    assert answers[0].status_code == 409
    assert _copies(tmp_path) == []
    assert main._processable == set() and main._conversion_unprocessed is None


def test_a_preparation_that_fails_leaves_nothing(tmp_path, held, monkeypatch):
    a = _folder(tmp_path, "B", ("a.docx", "b.docx", "c.pdf"))

    def broken(self, path):
        raise RuntimeError("boom")
    monkeypatch.setattr(dc.DocumentConverter, "check_pdf", broken)
    assert _prepare(a).status_code == 500
    assert _copies(tmp_path) == []


def test_a_scan_of_the_older_files_cannot_publish_afterwards(tmp_path, held):
    b = _folder(tmp_path, "B")
    generation = main._begin_detection()
    assert _prepare(b).status_code == 200
    assert main._publish_detection(generation, {"old": {}}) is False


def test_one_libreoffice_at_a_time(tmp_path, monkeypatch):
    """They share a profile: a second one hands its job to the first."""
    from pathlib import Path
    going, most = [], []

    def convert(cmd, **kw):
        going.append(1)
        most.append(len(going))
        threading.Event().wait(0.1)
        (Path(cmd[-2]) / (Path(cmd[-1]).stem + ".pdf")).write_bytes(b"%PDF")
        going.pop()
        return type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()
    monkeypatch.setattr(dc.subprocess, "run", convert)
    converter = dc.DocumentConverter()
    converter.soffice_path = "/fake/soffice"
    threads = [threading.Thread(target=converter.convert_to_pdf,
                                args=(tmp_path / f"{i}.docx", tmp_path)) for i in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert max(most) == 1


def test_the_answer_gives_the_size_and_time_of_each_source(tmp_path, held):
    folder = _folder(tmp_path, "B", ("a.docx",))
    with fitz.open() as doc:
        doc.new_page().insert_text((50, 50), "x")
        doc.save(str(folder / "z.pdf"))
    r = _prepare(folder).json()
    by_path = {d["path"]: d for d in r["documents"]}
    assert set(by_path) == {*r["pdf_files"], *r["converted_files"]}
    # Of the file in the user's folder, not of the converted copy.
    for path, source in ((r["converted_files"][0], "a.docx"), (r["pdf_files"][0], "z.pdf")):
        stat = (folder / source).stat()
        assert by_path[path]["source_size"] == stat.st_size
        assert by_path[path]["source_mtime_ns"] == stat.st_mtime_ns
    one = client.post("/api/file/process", json={"file_path": str(folder / "z.pdf")}).json()
    assert one["documents"][0]["source_size"] == (folder / "z.pdf").stat().st_size


def test_without_the_backend_each_run_still_has_its_own_folder(tmp_path, held):
    b = _folder(tmp_path, "B")
    first = ConversionService().process_folder(b).converted_files
    second = ConversionService().process_folder(b).converted_files
    assert not set(first) & set(second)
    assert not any(p.exists() for p in first) and all(p.exists() for p in second)
