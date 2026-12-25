"""
Pages are OCR'd several at a time. The result must be exactly what reading
them one by one gives: same text, same order, same pages marked unread, same
failures from the verifiers.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))
sys.path.insert(0, os.path.dirname(__file__))

import io
import threading
import time
from contextlib import closing

import fitz
import pytesseract
import pytest
from PIL import Image

import redactor
import text_extractor
from case_rules import any_case_for
from redactor import PDFRedactor, RedactionItem
from security_fixtures import ocr_words_for, text_png
from src.core.pii_detector import PIIMatch
from src.services.redaction_service import RedactionRequest, RedactionService
from test_redaction_residue import _tesseract_available
from text_extractor import TextExtractor, ocr_in_order

needs_tesseract = pytest.mark.skipif(not _tesseract_available(), reason="Tesseract not installed")
TIMEOUT = RuntimeError("Tesseract process timeout")   # what pytesseract raises
WIDTHS = {n: 300 + 20 * n for n in range(1, 21)}      # page number -> width in points


@pytest.fixture
def workers(monkeypatch):
    def use(count):
        monkeypatch.setattr(text_extractor, "ocr_workers", lambda: count)
        monkeypatch.setattr(redactor, "ocr_workers", lambda: count)
    use(4)
    return use


def _scan(path, pages, words=lambda n: f"Joe Bloggs page {n}"):
    """Image-only pages, each a different width so a mock can tell them apart."""
    doc = fitz.open()
    for n in range(1, pages + 1):
        page = doc.new_page(width=WIDTHS[n], height=200)
        page.insert_image(page.rect, stream=text_png(words(n), WIDTHS[n] * 3, 600, (60, 200), 60))
    doc.save(str(path))
    doc.close()
    return path


def _page_of(image):
    """Which page of _scan a 300 DPI render is of."""
    points = image.width * 72 / 300
    return min(WIDTHS, key=lambda n: abs(WIDTHS[n] - points))


def _fake_ocr(monkeypatch, name, answer):
    """Replace one pytesseract call with answer(page number), slowest first,
    so that an answer taken in order of finishing would be out of order."""
    calls = []

    def ocr(image, *args, **kwargs):
        n = _page_of(image)
        calls.append(n)
        time.sleep(0.02 * (4 - n % 4))
        result = answer(n)
        if isinstance(result, Exception):
            raise result
        return result
    monkeypatch.setattr(pytesseract, name, ocr)
    return calls


def _data(text):
    data = ocr_words_for(text, (60, 200, 600, 60))
    return {**data, "block_num": [1] * len(data["text"]), "line_num": [1] * len(data["text"])}


def _extractor():
    ex = TextExtractor()
    ex.tesseract_available = True
    return ex


class TestInOrder:

    IMAGE = Image.new("L", (10, 10))

    def _jobs(self, count, made=None):
        for n in range(count):
            if made is not None:
                made.append((n, threading.current_thread()))
            yield n, self.IMAGE.copy()

    def test_answers_come_in_the_order_asked(self):
        lock, count = threading.Lock(), iter(range(100))

        def read(image):
            with lock:
                n = next(count)
            time.sleep(0.02 if n % 2 == 0 else 0)
        with closing(ocr_in_order(self._jobs(9), read, 4)) as answers:
            assert [key for key, a in answers if a.result() is None] == list(range(9))

    def test_pictures_are_made_on_the_calling_thread_and_not_all_at_once(self):
        """PyMuPDF is not thread-safe, and 200 rendered pages would not fit."""
        made = []
        with closing(ocr_in_order(self._jobs(50, made), lambda i: None, 4)) as answers:
            next(answers)
            assert len(made) == 8
        assert {t for _, t in made} == {threading.current_thread()}

    def test_large_pictures_are_not_piled_up(self, monkeypatch):
        monkeypatch.setattr(text_extractor, "OCR_MAX_WAITING_PIXELS", 250)
        made = []
        with closing(ocr_in_order(self._jobs(50, made), lambda i: None, 4)) as answers:
            next(answers)
            assert len(made) == 3

    def test_one_worker_reads_nothing_ahead(self):
        made = []
        with closing(ocr_in_order(self._jobs(5, made), lambda i: None, 1)) as answers:
            next(answers)
            assert len(made) == 1

    def test_a_picture_that_cannot_be_made_fails_after_the_earlier_answers(self):
        def jobs():
            yield from self._jobs(2)
            raise ValueError("bad page")
        seen = []
        with pytest.raises(ValueError, match="bad page"):
            for key, answer in ocr_in_order(jobs(), lambda i: None, 4):
                seen.append(key)
        assert seen == [0, 1]

    def test_leaving_early_stops_at_once_and_leaves_nothing_running(self):
        started, running = [], []

        def read(image):
            started.append(1)
            running.append(1)
            time.sleep(0.1)
            running.pop()

        before = time.monotonic()
        with closing(ocr_in_order(self._jobs(50), read, 2)) as answers:
            next(answers)
        assert running == []
        assert len(started) <= 4          # never the whole window, let alone all 50
        assert time.monotonic() - before < 2


class TestTheProcess:

    def test_tesseract_gets_one_thread_and_nothing_else_does(self):
        assert pytesseract.pytesseract.subprocess_args()["env"]["OMP_THREAD_LIMIT"] == "1"
        assert os.environ.get("OMP_THREAD_LIMIT") != "1"

    def test_a_variable_set_later_still_reaches_tesseract(self, monkeypatch):
        """TESSDATA_PREFIX is set after import, and the bundled app needs it."""
        monkeypatch.setenv("TESSDATA_PREFIX", "/somewhere")
        assert pytesseract.pytesseract.subprocess_args()["env"]["TESSDATA_PREFIX"] == "/somewhere"

    @pytest.mark.parametrize("cores, expected", [(None, 1), (1, 1), (2, 1), (4, 2), (8, 4), (32, 4)])
    def test_worker_count(self, monkeypatch, cores, expected):
        monkeypatch.setattr(os, "cpu_count", lambda: cores)
        assert text_extractor.ocr_workers() == expected


class TestExtraction:

    @needs_tesseract
    def test_same_as_one_page_at_a_time(self, tmp_path, workers):
        """Real Tesseract: text, confidence, blocks and page lists."""
        pdf = _scan(tmp_path / "scan.pdf", 3)
        workers(1)
        serial = TextExtractor().extract_text_from_pdf(pdf)
        workers(4)
        side_by_side = TextExtractor().extract_text_from_pdf(pdf)
        assert "Bloggs" in serial["pages"][2]["text"]
        assert serial["ocr_pages"] == [1, 2, 3]
        assert side_by_side == serial
        assert list(side_by_side["pages"]) == [1, 2, 3]

    @pytest.mark.parametrize("error", [TIMEOUT, OSError("tesseract crashed")])
    def test_a_failed_page_is_unread_and_only_that_page(self, tmp_path, monkeypatch, workers, error):
        _fake_ocr(monkeypatch, "image_to_data",
                  lambda n: error if n == 3 else _data(f"Page {n}"))
        result = _extractor().extract_text_from_pdf(_scan(tmp_path / "scan.pdf", 6))
        assert result["unread_pages"] == [3]
        assert result["pages"][3]["method"] == "unread"
        assert result["ocr_pages"] == [1, 2, 4, 5, 6]
        assert [result["pages"][n]["text"] for n in (1, 2, 4, 5, 6)] == [
            "Page 1", "Page 2", "Page 4", "Page 5", "Page 6"]

    def test_a_page_that_cannot_be_drawn_is_unread(self, tmp_path, monkeypatch, workers):
        _fake_ocr(monkeypatch, "image_to_data", lambda n: _data(f"Page {n}"))
        real = text_extractor.render_page

        def draw(page, dpi):
            if page.number == 1:
                raise RuntimeError("cannot draw")
            return real(page, dpi)
        monkeypatch.setattr(text_extractor, "render_page", draw)
        result = _extractor().extract_text_from_pdf(_scan(tmp_path / "scan.pdf", 3))
        assert result["unread_pages"] == [2]
        assert result["ocr_pages"] == [1, 3]


class TestVerifiers:

    TEXTS = ["Bloggs"]

    def _both(self, workers, check):
        answers = []
        for count in (1, 4):
            workers(count)
            answers.append(check())
        assert answers[0] == answers[1]
        return answers[1]

    @pytest.mark.parametrize("bad", [
        {}, {2: "Mr Bloggs", 5: "Bloggs"}, {4: TIMEOUT}, {2: "Bloggs", 4: TIMEOUT, 5: "Bloggs"}])
    def test_the_render_check_reports_the_same_failures(self, tmp_path, monkeypatch, workers, bad):
        pdf = _scan(tmp_path / "scan.pdf", 6)
        _fake_ocr(monkeypatch, "image_to_string", lambda n: bad.get(n, "clean"))
        clean, failures = self._both(
            workers, lambda: PDFRedactor().verify_redaction_ocr(pdf, self.TEXTS))
        assert clean is (not bad)
        assert any("timeout" in f for f in failures) is (4 in bad)
        # Everything found before the failure is kept; nothing after it is claimed.
        assert any(f.startswith("Page 2:") for f in failures) is (2 in bad)
        assert any(f.startswith("Page 5:") for f in failures) is (5 in bad and 4 not in bad)

    @pytest.mark.parametrize("error", [None, TIMEOUT])
    def test_the_stored_image_check_reports_the_same_failures(
            self, tmp_path, monkeypatch, workers, error):
        pdf = tmp_path / "t.pdf"
        doc = fitz.open()
        page = doc.new_page()
        for n in range(1, 6):
            page.insert_image(fitz.Rect(50, 100 * n, 250, 100 * n + 50),
                              stream=text_png(str(n), 100 + n, 50, (5, 5), 20))
        doc.save(str(pdf))
        doc.close()

        def ocr(image, **kwargs):
            time.sleep(0.02 * (105 - image.width))
            if image.width == 104 and error:
                raise error
            return "Joe Bloggs" if image.width % 2 else "clean"
        monkeypatch.setattr(pytesseract, "image_to_string", ocr)
        clean, failures = self._both(
            workers, lambda: PDFRedactor().verify_no_hidden_residue(pdf, self.TEXTS))
        assert clean is False
        assert len(failures) == 3
        assert ("could not run" in failures[-1]) is (error is not None)

    def test_a_name_added_by_hand_in_lowercase_is_still_looked_for(
            self, tmp_path, monkeypatch, workers):
        """That rule lives in the caller's context, which a worker cannot see."""
        pdf = _scan(tmp_path / "scan.pdf", 3)
        _fake_ocr(monkeypatch, "image_to_string", lambda n: "young people")
        with any_case_for(["young"]):
            clean, _ = PDFRedactor().verify_redaction_ocr(pdf, ["young"])
        assert clean is False
        assert PDFRedactor().verify_redaction_ocr(pdf, ["Young"]) == (True, [])


class TestRedaction:

    def _pixels(self, path):
        with fitz.open(str(path)) as doc:
            return [p.get_pixmap(dpi=72).samples for p in doc]

    @needs_tesseract
    def test_same_file_contents_as_one_page_at_a_time(self, tmp_path, workers):
        src = _scan(tmp_path / "scan.pdf", 3)
        items = [RedactionItem(page_num=n, text="Joe Bloggs") for n in (1, 2, 3)]
        for count in (1, 4):
            workers(count)
            assert PDFRedactor().redact_pdf(src, tmp_path / f"{count}.pdf", items)[0]
        assert self._pixels(tmp_path / "1.pdf") == self._pixels(tmp_path / "4.pdf")
        assert self._pixels(tmp_path / "4.pdf") != self._pixels(src)

    def test_a_page_read_early_is_not_read_again(self, tmp_path, monkeypatch, workers):
        calls = _fake_ocr(monkeypatch, "image_to_data", lambda n: _data("Joe Bloggs"))
        src = _scan(tmp_path / "scan.pdf", 5)
        ok, message = PDFRedactor().redact_pdf(
            src, tmp_path / "out.pdf", [RedactionItem(page_num=n, text="Joe") for n in range(1, 6)])
        assert ok, message
        assert sorted(calls) == [1, 2, 3, 4, 5]

    def test_a_timeout_on_one_page_fails_the_document(self, tmp_path, monkeypatch, workers):
        _fake_ocr(monkeypatch, "image_to_data",
                  lambda n: TIMEOUT if n == 3 else _data("Joe Bloggs"))
        out = tmp_path / "out.pdf"
        ok, message = PDFRedactor().redact_pdf(
            _scan(tmp_path / "scan.pdf", 5), out,
            [RedactionItem(page_num=n, text="Joe") for n in range(1, 6)])
        assert ok is False and "timeout" in message
        assert not out.exists()

    def test_an_early_answer_is_not_used_for_a_picture_that_has_changed(self, monkeypatch, workers):
        calls = []
        monkeypatch.setattr(redactor, "_ocr_words",
                            lambda img: calls.append(1) or [img.getpixel((0, 0))])
        old = {n: Image.new("RGB", (50, 50), (n, 0, 0)) for n in (1, 2, 3)}
        changed = Image.new("RGB", (50, 50), (99, 0, 0))
        with closing(redactor._ReadAhead([1, 2, 3], old.get)) as ahead:
            assert ahead.words(1, old[1].copy()) == [(1, 0, 0)]
            assert len(calls) <= 3                                   # not read twice
            assert ahead.words(2, changed) == [(99, 0, 0)]
            assert ahead.words(3, old[3].copy()) == [(3, 0, 0)]
            assert ahead.words(4, changed) == [(99, 0, 0)]           # never asked for early
        assert len(calls) == 5

    def test_a_picture_that_could_not_be_read_early_does_not_lose_the_rest(self, monkeypatch, workers):
        monkeypatch.setattr(redactor, "_ocr_words", lambda img: [img.getpixel((0, 0))])
        good = {n: Image.new("RGB", (50, 50), (n, 0, 0)) for n in (1, 3)}
        with closing(redactor._ReadAhead([1, 2, 3], good.__getitem__)) as ahead:
            assert ahead.words(2, good[1]) == [(1, 0, 0)]
            assert ahead.words(3, good[3]) == [(3, 0, 0)]

    def test_a_rendered_page_has_the_same_pixels_as_its_png(self, tmp_path):
        with fitz.open(str(_scan(tmp_path / "scan.pdf", 1))) as doc:
            png = Image.open(io.BytesIO(doc[0].get_pixmap(dpi=300).tobytes("png")))
            picture = text_extractor.render_page(doc[0], 300)
            assert (picture.mode, picture.size) == (png.mode, png.size)
            assert picture.tobytes() == png.tobytes()


def _request(folder, docs):
    match = lambda n: PIIMatch(text="Joe", category="Student name", confidence=0.95,
                               page_num=n, line_num=1, context="")
    return RedactionRequest(
        folder_path=folder, student_name="Joe Bloggs", documents=docs,
        detected_pii={d: {"matches": [match(n) for n in range(1, 6)],
                          "text_data": {"ocr_pages": []}} for d in docs},
        user_selections={f"{d}_{i}": True for d in docs for i in range(5)})


class TestTheRun:

    def test_cancel_during_ocr_stops_before_the_next_document(self, tmp_path, monkeypatch, workers):
        cancelled = threading.Event()
        docs = [_scan(tmp_path / f"{name}.pdf", 5) for name in "ab"]

        def words(n):
            cancelled.set()   # the user presses Cancel while page OCR is going on
            return _data("Joe Bloggs")
        calls = _fake_ocr(monkeypatch, "image_to_data", words)
        _fake_ocr(monkeypatch, "image_to_string", lambda n: "clean")
        results = RedactionService().execute(
            _request(tmp_path, docs), should_cancel=cancelled.is_set)
        assert results.cancelled is True
        assert [r.document_name for r in results.document_results] == ["a.pdf"]
        assert results.document_results[0].success is True
        assert len(calls) == 5          # nothing of the second document was started
        assert not [t for t in threading.enumerate() if t.name.startswith("ocr")]

    def test_real_pages_are_reported_on_the_calling_thread(self, tmp_path, monkeypatch, workers):
        _fake_ocr(monkeypatch, "image_to_data", lambda n: _data("Joe Bloggs"))
        _fake_ocr(monkeypatch, "image_to_string", lambda n: "clean")
        seen, threads = [], set()

        def on_progress(*report):
            seen.append(report)
            threads.add(threading.current_thread())
        doc = _scan(tmp_path / "a.pdf", 5)
        RedactionService().execute(_request(tmp_path, [doc]), on_progress=on_progress)
        pages = [(n, 5) for n in range(1, 6)]
        assert seen == (
            [("redacting", 1, None, None)] + [("redacting", 1, *p) for p in pages]
            + [("checking", 1, None, None)] + [("checking", 1, *p) for p in pages] * 2)
        assert threads == {threading.current_thread()}

    def test_a_broken_progress_callback_never_breaks_the_work(self, tmp_path, monkeypatch, workers):
        _fake_ocr(monkeypatch, "image_to_data", lambda n: _data("Joe Bloggs"))
        _fake_ocr(monkeypatch, "image_to_string", lambda n: "clean")

        def broken(page, count):
            raise RuntimeError("screen gone")
        src, out = _scan(tmp_path / "a.pdf", 3), tmp_path / "out.pdf"
        tool = PDFRedactor()
        assert tool.redact_pdf(src, out, [RedactionItem(page_num=1, text="Joe")], on_page=broken)[0]
        assert tool.verify_redaction_ocr(out, ["Joe"], broken) == (True, [])
        assert tool.verify_no_hidden_residue(out, ["Joe"], broken) == (True, [])
