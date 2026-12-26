"""
Text Extractor
Extracts text from PDFs using native text layer and OCR fallback.
"""

import os
import re
import threading
import unicodedata
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing

import fitz  # PyMuPDF
from pathlib import Path
from typing import Callable, Dict, Iterable, Iterator, List, Optional, Tuple
import numpy as np
import pytesseract
from PIL import Image
import io

# How long one Tesseract call may take. A dense A4 page at 300 DPI takes a few
# seconds; a call that hangs would otherwise hold the whole run for ever.
# pytesseract kills the process and raises RuntimeError when it is reached.
# The redactor and its verifiers use the same limit.
OCR_TIMEOUT_SECONDS = 120

# Pictures handed to Tesseract but not yet used, in pixels. Keeps a document
# of very large pictures from filling the memory: about eight A4 pages at
# 300 DPI, or three at 600.
OCR_MAX_WAITING_PIXELS = 100_000_000


def ocr_workers() -> int:
    """How many Tesseract processes may run side by side."""
    return min(4, max(1, (os.cpu_count() or 1) // 2))


def _one_thread_per_tesseract() -> None:
    """
    Give every Tesseract process OMP_THREAD_LIMIT=1.

    A Tesseract built with OpenMP (the usual Windows one) starts several
    threads of its own, and side by side they would fight over the cores.
    pytesseract starts each process with os.environ and has no setting for
    this, so the variable is added to the copy it passes on. os.environ itself
    is left alone: LibreOffice and the language model must not see it.
    """
    module = pytesseract.pytesseract
    real = module.subprocess_args
    if getattr(real, 'one_thread', False):
        return  # this file can be imported under two names

    def subprocess_args(*args, **kwargs):
        popen = real(*args, **kwargs)
        popen['env'] = {**popen['env'], 'OMP_THREAD_LIMIT': '1'}
        return popen

    subprocess_args.one_thread = True
    module.subprocess_args = subprocess_args


_one_thread_per_tesseract()


def render_page(page: fitz.Page, dpi: int) -> Image.Image:
    """
    The page as displayed, as an RGB picture. Raises when it cannot be drawn.

    Copies the pixels straight across. Going through a PNG gives the same ones
    and takes four times as long as drawing the page does.
    """
    pix = page.get_pixmap(dpi=dpi)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def ocr_in_order(jobs: Iterable[Tuple[object, Image.Image]],
                 read: Callable[[Image.Image], object],
                 workers: Optional[int] = None) -> Iterator[Tuple[object, Future]]:
    """
    Run read(image) for each (key, image) in `jobs`, several side by side, and
    yield (key, future) in the order the jobs came.

    `jobs` is a generator and runs on the calling thread, only a few pictures
    ahead of the reader. That is where all PyMuPDF work belongs: it is not
    thread-safe, so `read` must never touch a document or a page. `read` also
    runs without the caller's context, so it must not ask case_rules anything.

    Errors surface where they would have one page at a time: one from `read`
    when its future is asked for, one from `jobs` after every earlier answer.

    Use it inside contextlib.closing(). Leaving early drops the pictures not
    yet started and waits for the few Tesseract is on, so nothing is still
    running, or on disk, once the caller moves on.
    """
    workers = workers or ocr_workers()
    ahead = 2 * workers if workers > 1 else 1
    jobs = iter(jobs)
    waiting: deque = deque()
    more, job_error = True, None
    pool = ThreadPoolExecutor(workers, thread_name_prefix='ocr')
    try:
        while True:
            while more and (not waiting or (
                    len(waiting) < ahead
                    and sum(size for _, _, size in waiting) < OCR_MAX_WAITING_PIXELS)):
                try:
                    key, image = next(jobs)
                except StopIteration:
                    more = False
                except Exception as e:
                    more, job_error = False, e
                else:
                    waiting.append((key, pool.submit(read, image),
                                    image.width * image.height))
                    del image  # the pool's copy goes as soon as it is read
            if not waiting:
                if job_error is not None:
                    raise job_error
                return
            key, answer, _ = waiting.popleft()
            yield key, answer
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


# As long as the dependency check waits (conversion_service).
TESSERACT_CHECK_SECONDS = 15


def tesseract_answers(ask_version: Callable[[], object]) -> bool:
    """
    Whether Tesseract gives its version in time. pytesseract puts no limit on
    that question, so one that hangs would stall the caller for ever. No answer
    counts as no Tesseract, and callers already treat that as "not read".
    """
    answered = []

    def ask():
        try:
            ask_version()
            answered.append(True)
        except BaseException:   # pytesseract raises SystemExit on a bad version
            pass

    thread = threading.Thread(target=ask, daemon=True)
    thread.start()
    thread.join(TESSERACT_CHECK_SECONDS)
    return bool(answered)


def _normalise_text(text: str) -> str:
    """NFKC normalise and replace smart quotes with ASCII equivalents."""
    text = unicodedata.normalize('NFKC', text)
    text = text.replace('\u2018', "'").replace('\u2019', "'")
    text = text.replace('\u201C', '"').replace('\u201D', '"')
    return text


def _is_straight(item: tuple) -> bool:
    """A box, or a line straight across or down: the borders of a table."""
    return item[0] == 're' or item[0] == 'l' and (
        abs(item[1].x - item[2].x) < 0.5 or abs(item[1].y - item[2].y) < 0.5)


# The share of a page from which a picture OCR finds no words in is reported.
# A crest 5 cm square is 4% of an A4 page.
LARGE_PICTURE = 0.05


class TextExtractor:
    """Extracts text from PDF documents with OCR support"""

    def __init__(self):
        from binary_resolver import resolve_tesseract, resolve_tessdata
        tesseract_path = resolve_tesseract()
        if tesseract_path:
            pytesseract.pytesseract.tesseract_cmd = tesseract_path
        tessdata_path = resolve_tessdata()
        if tessdata_path:
            os.environ.setdefault("TESSDATA_PREFIX", tessdata_path)
        self.tesseract_available = self._check_tesseract()
        # OCR text per image xref for the document being extracted. A
        # Word-converted PDF references one logo image from every page; without
        # this it is OCR'd once per page instead of once per document.
        # None means the image could not be read, which is not the same as "".
        self._image_ocr_cache: Dict[int, Optional[str]] = {}
        # Whether a picture is empty paper, by xref, for the same document.
        self._blank_pictures: Dict[int, bool] = {}

    def _check_tesseract(self) -> bool:
        """Check if Tesseract is installed and accessible"""
        return tesseract_answers(lambda: pytesseract.get_tesseract_version())

    def extract_text_from_pdf(self, pdf_path: Path) -> Dict:
        """
        Extract text from PDF with OCR fallback for image-based pages

        Args:
            pdf_path: Path to PDF file

        Returns:
            Dictionary with:
            {
                'pages': {
                    page_num: {
                        'text': str,
                        'method': 'native', 'ocr' or 'unread',
                        'confidence': float (for OCR),
                        'blocks': List[Dict]  # Text blocks with coordinates
                        'image_text': str  # OCR of images embedded in a native page
                    }
                },
                'total_pages': int,
                'ocr_pages': List[int],  # Pages that required OCR
                # Pages (1-based) with content nobody could read: OCR failed,
                # timed out or was not available. Never treat as "no text".
                'unread_pages': List[int],
                # Pages whose own text WAS read, but holding a picture that
                # was not, or in which OCR found nothing.
                'unread_image_pages': List[int],
                # Pages with something to see where OCR answered but found no
                # words: handwriting, a photo, a very poor scan. Not checked
                # either (services/unchecked.py counts them as unread).
                'ocr_empty_pages': List[int]
            }
        """
        result = {
            'pages': {},
            'total_pages': 0,
            'ocr_pages': [],
            'unread_pages': [],
            'unread_image_pages': [],
            'ocr_empty_pages': []
        }
        self._image_ocr_cache = {}
        self._blank_pictures = {}

        try:
            with fitz.open(str(pdf_path)) as doc:
                result['total_pages'] = len(doc)

                drafts: List[Dict] = []
                read_pages: Dict[int, Tuple[str, float]] = {}
                with closing(ocr_in_order(self._ocr_jobs(doc, drafts), self._ocr_image)) as answers:
                    for (kind, number), answer in answers:
                        try:
                            text, confidence = answer.result()
                        except Exception as e:
                            # Exception type only: the message can quote the file path.
                            print(f"OCR error on {kind} {number}: {type(e).__name__}")
                            continue
                        if kind == 'page':
                            read_pages[number] = (text, confidence)
                        else:
                            self._image_ocr_cache[number] = text.strip()

                for page_num, draft in enumerate(drafts, start=1):
                    page_data = self._finish_page(draft, page_num, read_pages.get(page_num))
                    result['pages'][page_num] = page_data

                    if page_data['method'] == 'ocr':
                        result['ocr_pages'].append(page_num)
                    if self._found_nothing(doc, page_num, draft, page_data,
                                           read_pages.get(page_num)):
                        result['ocr_empty_pages'].append(page_num)
                        if page_data['method'] == 'native' and not page_data.get('image_unread'):
                            result['unread_image_pages'].append(page_num)
                    if page_data['method'] == 'unread':
                        result['unread_pages'].append(page_num)
                    elif page_data.get('image_unread'):
                        result['unread_pages'].append(page_num)
                        result['unread_image_pages'].append(page_num)

        except Exception as e:
            raise Exception(f"Error extracting text from PDF: {str(e)}")

        return result

    def _ocr_jobs(self, doc: fitz.Document, drafts: List[Dict]) -> Iterator[Tuple[Tuple, Image.Image]]:
        """
        Read what each page holds as text, adding one draft per page, and yield
        every picture that needs OCR: (('page', page number), whole page) or
        (('image', xref), a picture on a text page).

        A picture that cannot be made is not yielded. Its page or xref then
        has no answer, which is what marks it unread.
        """
        for page_num in range(1, len(doc) + 1):
            page = doc[page_num - 1]
            draft = self._draft_page(page)
            drafts.append(draft)
            if draft['needs_ocr']:
                try:
                    image = render_page(page, 300)  # High DPI for better OCR
                except Exception as e:
                    print(f"OCR error on page {page_num}: {type(e).__name__}")
                else:
                    yield ('page', page_num), image
            for xref in draft['image_xrefs']:
                if not self.tesseract_available or xref in self._image_ocr_cache:
                    continue
                # Unread until an answer arrives. Also keeps a picture used on
                # every page from being read more than once.
                self._image_ocr_cache[xref] = None
                try:
                    img_dict = doc.extract_image(xref)
                    if not img_dict or not img_dict.get('image'):
                        continue
                    image = Image.open(io.BytesIO(img_dict['image'])).convert("RGB")
                except Exception as e:
                    print(f"OCR error on image {xref}: {type(e).__name__}")
                else:
                    yield ('image', xref), image

    def _draft_page(self, page: fitz.Page) -> Dict:
        """
        What a page gives without OCR, including the values of PDF form
        widgets (AcroForm fields), which are stored in a separate layer from
        the content stream.
        """
        # Try native text extraction first
        text = _normalise_text(page.get_text())
        blocks = page.get_text("dict")["blocks"]

        # Extract form widget values (AcroForm fields live outside the content stream)
        widget_text = self._extract_widget_values(page)
        if widget_text:
            text = text.rstrip() + "\n" + widget_text

        # Check if page has meaningful text
        native = len(text.strip()) > 50  # Arbitrary threshold - adjust as needed
        # A title page or a small table is short, but it is all there.
        if text.strip() and not native:
            native = self._is_all_text(page, text)
        draft = {'text': text, 'blocks': blocks, 'native': native,
                 'needs_ocr': not native and self.tesseract_available,
                 'image_xrefs': [], 'images_listed': True, 'unread': False,
                 'pictures': []}
        try:
            draft['pictures'] = self._large_pictures(page)
        except Exception:
            draft['pictures'] = [0]   # cannot be told: one that nothing can read
        if native:
            try:
                draft['image_xrefs'] = [i[0] for i in page.get_images(full=True)]
            except Exception:
                draft['images_listed'] = False
        elif text.strip() and len(draft['pictures']) > 1:
            # Read one by one as well: reading the page as a whole does not
            # say which of them gave nothing.
            draft['image_xrefs'] = [xref for xref in draft['pictures'] if xref]
        if not native:
            # If it is not OCR'd, that matters only when the page has something
            # a text layer cannot hold: a short title page was read in full, a
            # scan was not.
            draft['unread'] = self.tesseract_available or self._has_graphics(page)
        return draft

    def _finish_page(self, draft: Dict, page_num: int,
                     ocr: Optional[Tuple[str, float]]) -> Dict:
        """The result for one page. `ocr` is (text, confidence) if it was OCR'd."""
        if draft['native']:
            image_text, images_read = self._image_text(draft)
            return {
                'text': draft['text'],
                'method': 'native',
                'confidence': 1.0,
                'blocks': self._format_blocks(draft['blocks'], page_num),
                # A screenshot pasted into a report carries names, phone
                # numbers and emails the text layer never sees. Kept SEPARATE
                # from 'text': detection reads both, but the de-identified
                # output is rebuilt from the page's own text and must not
                # pick up position-less OCR noise via the cached-text fallback.
                'image_text': image_text,
                'image_unread': not images_read,
            }

        if ocr is not None:
            ocr_text, confidence = ocr
            ocr_text = self._with_own_text(draft['text'], ocr_text)
            return {
                'text': ocr_text,
                'method': 'ocr',
                'confidence': confidence,
                'blocks': self._format_ocr_blocks(ocr_text, page_num)
            }

        unread = draft['unread']
        return {
            'text': draft['text'],
            'method': 'unread' if unread else 'native',
            'confidence': 0.0 if unread else 0.5,  # Low confidence
            'blocks': self._format_blocks(draft['blocks'], page_num)
        }

    @staticmethod
    def _with_own_text(own: str, ocr_text: str) -> str:
        """
        A page's own text, then the lines only OCR saw. The page's own words
        are exact and OCR can miss them altogether, so they are never dropped.
        A line OCR read from them is left out, or each item would be offered
        twice.
        """
        if not own.strip():
            return ocr_text

        def words(line):
            return f" {' '.join(line.split())} "

        # One line against one line, exactly: a label and number that OCR put
        # side by side may be found only that way.
        known = [words(line) for line in own.split("\n")]
        extra = [line for line in ocr_text.split("\n")
                 if line.strip() and not any(words(line) in k for k in known)]
        return "\n".join([own.rstrip(), *extra])

    @staticmethod
    def _is_all_text(page: fitz.Page, text: str) -> bool:
        """
        Whether nothing on the page but its text could hold words: no picture,
        no note, no letter without a character behind it, and no drawing except
        the straight lines and boxes of a table.
        """
        try:
            if any(unicodedata.category(c) in ('Co', 'Cn') or c == '\ufffd' for c in text):
                return False
            if page.get_image_info() or any(
                    a[1] != fitz.PDF_ANNOT_WIDGET for a in page.annot_xrefs()):
                return False
            drawn = [item for d in page.get_drawings() for item in d['items']]
            return len(drawn) <= 100 and all(_is_straight(item) for item in drawn)
        except Exception:
            return False

    def _large_pictures(self, page: fitz.Page) -> List[int]:
        """
        The xref of every picture covering LARGE_PICTURE of the page or more, 0
        for one stored in the page itself. Smaller ones are taken for logos: a
        crest on every page of a report must not mark all of it unchecked.
        """
        def large(info):
            shown = fitz.Rect(info['bbox']) & page.rect
            return shown.is_valid and abs(shown) >= LARGE_PICTURE * abs(page.rect)

        if not any(large(info) for info in page.get_image_info()):
            return []   # the cheap question first: xrefs=True reads every picture
        return list(dict.fromkeys(
            info['xref'] for info in page.get_image_info(xrefs=True) if large(info)))

    def _found_nothing(self, doc: fitz.Document, page_num: int, draft: Dict, page_data: Dict,
                       ocr: Optional[Tuple[str, float]]) -> bool:
        """
        Whether something on the page could hold words and OCR found none. What
        the page's own text says is no answer to that. In doubt, yes.
        """
        page = doc[page_num - 1]
        own = draft['text'].strip()
        if page_data['method'] == 'ocr' and not own:
            return not ocr[0].strip() and not self._looks_blank(lambda: render_page(page, 150))
        if page_data['method'] == 'unread':
            return False   # already reported
        pictures = draft['pictures']
        if page_data['method'] == 'ocr' and len(pictures) < 2:
            # The page was read as one picture: did that add anything?
            if page_data['text'].strip() != own:
                return False
            if not pictures:
                return self._large_drawing(page)
            return not self._picture_is_blank(doc, pictures[0])
        return any(not self._image_ocr_cache.get(xref) and not self._picture_is_blank(doc, xref)
                   for xref in pictures)

    @staticmethod
    def _large_drawing(page: fitz.Page) -> bool:
        """Whether curves and slanted lines, which could be letters or
        handwriting, take up LARGE_PICTURE of the page together."""
        try:
            covered = fitz.Rect()
            for drawing in page.get_drawings():
                if not all(_is_straight(item) for item in drawing['items']):
                    covered |= drawing['rect']
            return abs(covered & page.rect) >= LARGE_PICTURE * abs(page.rect)
        except Exception:
            return True

    def _picture_is_blank(self, doc: fitz.Document, xref: int) -> bool:
        if xref not in self._blank_pictures:
            self._blank_pictures[xref] = bool(xref) and self._looks_blank(
                lambda: Image.open(io.BytesIO(doc.extract_image(xref)['image'])))
        return self._blank_pictures[xref]

    @staticmethod
    def _looks_blank(picture: Callable[[], Image.Image]) -> bool:
        """
        Whether a picture is empty paper. Marks count when they stand out from
        the paper's own shade and grain and lie close together, as the strokes
        of a letter do: specks are scattered. In doubt it is not blank.
        """
        try:
            image = picture().convert("L")
            if max(image.size) > 2500:
                image.thumbnail((2500, 2500))
            shades = np.asarray(image, dtype=np.int16)
            away = np.abs(shades - int(np.median(shades)))
            marked = away > max(8, 4 * float(np.median(away)))
            high, wide = (n - n % 8 for n in marked.shape)
            if not high or not wide:
                return False
            squares = marked[:high, :wide].reshape(high // 8, 8, wide // 8, 8).sum(axis=(1, 3))
            return int((squares >= 6).sum()) < 2
        except Exception:
            return False

    @staticmethod
    def _has_graphics(page: fitz.Page) -> bool:
        """Whether the page draws a picture or shapes that could hold words."""
        try:
            return bool(page.get_image_info() or page.get_drawings())
        except Exception:
            return True

    def _extract_widget_values(self, page: fitz.Page) -> str:
        """
        Extract text values from PDF form widgets (AcroForm fields).

        Form field values live in a separate layer from the page content stream
        and are invisible to page.get_text(). This method reads them via the
        widget API so the PII detector can find names in filled form fields.

        Returns:
            Newline-joined string of non-empty widget values, or empty string.
        """
        values = []
        try:
            for widget in page.widgets():
                val = widget.field_value
                if val and isinstance(val, str) and val.strip():
                    values.append(val.strip())
        except Exception:
            pass  # Page has no widgets or widget API unavailable
        return "\n".join(values)

    def _image_text(self, draft: Dict) -> Tuple[str, bool]:
        """
        The OCR of every image embedded in a text-layer page, newline-joined.
        Returns (text, whether every image could be read).

        Same source pixels the redactor's Stage 2 (_redact_embedded_images)
        OCRs when blacking an item out, so what detection offers is what
        redaction can find. Cached per xref for the document. Images that
        cannot be decoded, and OCR failures, contribute no text and make the
        second value False — the page's own text is unaffected.
        """
        read = [self._image_ocr_cache.get(xref) for xref in draft['image_xrefs']]
        return ("\n".join(text for text in read if text),
                draft['images_listed'] and None not in read)

    def _ocr_image(self, img: Image.Image) -> Tuple[str, float]:
        """
        OCR a PIL image, preserving line structure. Returns (text, confidence).
        Raises when Tesseract fails or times out: returning "" made an unread
        page look like an empty one. Runs on a worker thread (ocr_in_order).
        """
        ocr_data = pytesseract.image_to_data(
            img, output_type=pytesseract.Output.DICT, timeout=OCR_TIMEOUT_SECONDS
        )

        # Extract text with line structure preserved
        confidences = []
        current_line_key = None
        lines_out = []
        current_words = []
        for i, word in enumerate(ocr_data['text']):
            if int(ocr_data['conf'][i]) < 0 or not str(word).strip():
                continue
            conf = int(ocr_data['conf'][i])
            if conf > 0:
                confidences.append(conf)
            line_key = (ocr_data['block_num'][i], ocr_data['line_num'][i])
            if line_key != current_line_key:
                if current_words:
                    lines_out.append(' '.join(current_words))
                current_words = [str(word)]
                current_line_key = line_key
            else:
                current_words.append(str(word))
        if current_words:
            lines_out.append(' '.join(current_words))
        text = _normalise_text('\n'.join(lines_out))
        avg_confidence = sum(confidences) / len(confidences) if confidences else 0
        confidence = avg_confidence / 100.0  # Convert to 0-1 scale

        return text, confidence

    def _format_blocks(self, blocks: List, page_num: int) -> List[Dict]:
        """Format text blocks with coordinates"""
        formatted = []
        for block in blocks:
            if block.get('type') == 0:  # Text block
                formatted.append({
                    'page': page_num,
                    'bbox': block['bbox'],  # (x0, y0, x1, y1)
                    'text': block.get('text', ''),
                    'lines': block.get('lines', [])
                })
        return formatted

    def _format_ocr_blocks(self, text: str, page_num: int) -> List[Dict]:
        """Format OCR text as simple blocks (no precise coordinates available)"""
        # For OCR, we don't have precise coordinates, so create a single block
        return [{
            'page': page_num,
            'bbox': None,
            'text': text,
            'lines': text.split('\n')
        }]

    def get_text_with_coordinates(self, pdf_path: Path, page_num: int) -> List[Tuple[str, Tuple[float, float, float, float]]]:
        """
        Extract text with bounding box coordinates for a specific page

        Args:
            pdf_path: Path to PDF
            page_num: Page number (1-indexed)

        Returns:
            List of tuples: (text, (x0, y0, x1, y1))
        """
        results = []

        try:
            with fitz.open(str(pdf_path)) as doc:
                page = doc[page_num - 1]

                # Get text with coordinates
                blocks = page.get_text("dict")["blocks"]

                for block in blocks:
                    if block.get('type') == 0:  # Text block
                        for line in block.get('lines', []):
                            for span in line.get('spans', []):
                                text = span.get('text', '').strip()
                                bbox = span.get('bbox')
                                if text and bbox:
                                    results.append((text, bbox))

        except Exception as e:
            print(f"Error extracting coordinates: {str(e)}")

        return results
