"""The dependency check must answer even when Tesseract does not."""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

import threading
import time

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from src.services import conversion_service
from src.services.conversion_service import ConversionService

client = TestClient(app)


@pytest.fixture
def stuck(monkeypatch):
    """Tesseract starts and never answers, until the test is over."""
    release = threading.Event()
    monkeypatch.setattr("pytesseract.get_tesseract_version", lambda: release.wait(20))
    monkeypatch.setattr(conversion_service, "TESSERACT_CHECK_SECONDS", 0.2, raising=False)
    yield
    release.set()


def test_a_tesseract_that_never_answers_is_not_available(stuck):
    started = time.monotonic()
    deps = ConversionService().check_dependencies()
    assert time.monotonic() - started < 10
    assert deps.tesseract_ok is False
    assert "not responding" in deps.tesseract_message


def test_the_route_answers_too(stuck):
    r = client.get("/api/dependencies/check")
    assert r.status_code == 200
    assert r.json()["tesseract_ok"] is False
    assert "not responding" in r.json()["tesseract_message"]


def test_preparing_files_does_not_wait_for_it(stuck, tmp_path):
    started = time.monotonic()
    ConversionService().process_folder(tmp_path)
    assert time.monotonic() - started < 10


@pytest.mark.parametrize("works", [True, False])
def test_an_answer_is_passed_on(monkeypatch, works):
    def version():
        if not works:
            raise OSError("not found")
        return "5.0"
    monkeypatch.setattr("pytesseract.get_tesseract_version", version)
    deps = ConversionService().check_dependencies()
    assert deps.tesseract_ok is works
    assert deps.tesseract_message == ("Available" if works else "Not found")
