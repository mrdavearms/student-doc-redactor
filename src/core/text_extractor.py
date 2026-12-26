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
import hashlib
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


# The share of a page that pictures must cover together before one that OCR
# finds no words in is reported. A crest 5 cm square is 4% of an A4 page.
LARGE_PICTURE = 0.05

# Shapes with no letter behind them. A private-use sign by itself is a bullet.
_UNREADABLE = re.compile(
    r'\ufffd|[\x01-\x08\x0e-\x1f\x7f]|[\ue000-\uf8ff]\s?[\ue000-\uf8ff]')


def _groups(boxes: List[fitz.Rect]) -> List[fitz.Rect]:
    """One box around each group of boxes that touch, or nearly."""
    groups: List[fitz.Rect] = []
    for box in boxes:
        box = fitz.Rect(box)
        while True:
            near = [g for g in groups if g.intersects(box + (-3, -3, 3, 3))]
            if not near:
                break
            for g in near:
                box |= g
                groups.remove(g)
        groups.append(box)
        if len(groups) > 40:   # scattered bits: read them as one
            whole = fitz.Rect(groups[0])
            for g in groups:
                whole |= g
            groups = [whole]
    return groups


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
        # What OCR read in each region that shows more than the page's own
        # text, by its pixels: a banner on every page is read once. None means
        # it was not read; "" that nothing was found.
        self._region_text: Dict[bytes, Optional[str]] = {}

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
        self._region_text = {}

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
                            where = '' if kind == 'region' else f' {number}'
                            print(f"OCR error on {kind}{where}: {type(e).__name__}")
                            continue
                        if kind == 'page':
                            read_pages[number] = (text, confidence)
                        elif kind == 'region':
                            self._region_text[number] = text.strip()
                        else:
                            self._image_ocr_cache[number] = text.strip()

                for page_num, draft in enumerate(drafts, start=1):
                    page_data = self._finish_page(draft, page_num, read_pages.get(page_num))
                    result['pages'][page_num] = page_data

                    if page_data['method'] == 'ocr':
                        result['ocr_pages'].append(page_num)
                    if page_data['method'] != 'unread' and not self._all_read(
                            draft, read_pages.get(page_num)):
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
        every picture that needs OCR: (('page', page number), whole page),
        (('image', xref), a picture on a text page) or (('region', its key),
        part of a page as displayed).

        A picture that cannot be made is not yielded. Its page, xref or region
        then has no answer, which is what marks it unread.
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
                    draft['page_blank'] = self._looks_blank(image)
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
            yield from self._region_jobs(page, draft)

    def _region_jobs(self, page: fitz.Page, draft: Dict) -> Iterator[Tuple[Tuple, Image.Image]]:
        """The regions of a page that OCR must answer for, unless plain."""
        try:
            regions = self._other_regions(page, short=not draft['native'])
            if draft['needs_ocr'] and not self._own_words(page):
                # Nothing but what OCR sees: the page itself is the region.
                draft['page_is_region'] = True
                regions = regions if len(regions) > 1 else []
            pictures = self._region_pictures(page, regions) if regions else []
            stored = [(fitz.Rect(i['bbox']) * page.rotation_matrix, i['xref'])
                      for i in page.get_image_info(xrefs=True)
                      if i['xref'] in draft['image_xrefs']] if pictures else []
        except Exception as e:
            print(f"Page parts could not be drawn: {type(e).__name__}")
            draft['regions_known'] = False
            return
        for region, picture in zip(regions, pictures):
            if self._looks_blank(picture):
                continue
            same = next((xref for box, xref in stored
                         if region in box + (-3, -3, 3, 3) and box in region + (-3, -3, 3, 3)
                         and self._shows_as_stored(page.parent, xref, picture.crop((
                             *(round((a - b) * 300 / 72) for a, b in zip(box.tl, region.tl)),
                             *(round((a - b) * 300 / 72) for a, b in zip(box.br, region.tl)))))), None)
            if same:
                draft['regions'].append(same)   # read already, as a picture
                continue
            key = hashlib.sha256(repr(picture.size).encode() + picture.tobytes()).digest()
            draft['regions'].append(key)
            if key in self._region_text:
                continue
            self._region_text[key] = None
            if self.tesseract_available:
                # Tesseract misses words that touch the edge of a picture.
                paper = Image.new("RGB", (picture.width + 60, picture.height + 60), "white")
                paper.paste(picture, (30, 30))
                yield ('region', key), paper

    @staticmethod
    def _shows_as_stored(doc: fitz.Document, xref: int, shown: Image.Image) -> bool:
        """
        Whether the page shows a stored picture as it is: no mask, nothing over
        it, not turned. Compared in squares of 16 pixels. Where the stored one
        is even, hardly any difference is allowed: faint words may show there.
        """
        def squares(image):
            high, wide = image.height // 16, image.width // 16
            return np.asarray(image, dtype=np.float32)[:high * 16, :wide * 16].reshape(
                high, 16, wide, 16)

        try:
            stored = Image.open(io.BytesIO(doc.extract_image(xref)['image'])).convert("L")
            stored = squares(stored.resize(shown.size))
            shown = squares(shown.convert("L"))
            uneven = np.pad(stored.max(axis=(1, 3)) - stored.min(axis=(1, 3)), 1, mode='edge')
            uneven = np.max([np.roll(uneven, (i, j), (0, 1)) for i in (-1, 0, 1) for j in (-1, 0, 1)],
                            axis=0)[1:-1, 1:-1]
            apart = np.abs(stored.mean(axis=(1, 3)) - shown.mean(axis=(1, 3)))
            return bool((apart <= 3 + 0.08 * uneven)[1:-1, 1:-1].all())   # not its blurred border
        except Exception:
            return False

    def _region_answer(self, key) -> str:
        """What OCR read in a region, by its key or its picture's xref."""
        answers = self._image_ocr_cache if isinstance(key, int) else self._region_text
        return answers.get(key) or ''

    def _all_read(self, draft: Dict, ocr: Optional[Tuple[str, float]]) -> bool:
        """
        Whether every part of the page that shows something other than its own
        text gave words to OCR, or is plain. In doubt, no.
        """
        if not draft['regions_known'] or draft['unreadable']:
            return False
        if draft['page_is_region'] and not (ocr and ocr[0].strip()) and not draft['page_blank']:
            return False
        return all(re.search(r'\w', self._region_answer(key)) for key in draft['regions'])
    def _draft_page(self, page: fitz.Page) -> Dict:
        """
        What a page gives without OCR, including the values of PDF form
        widgets (AcroForm fields), which are stored in a separate layer from
        the content stream.
        """
        # Try native text extraction first
        raw = page.get_text()
        text = _normalise_text(raw)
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
                 # What _all_read asks about
                 'unreadable': bool(_UNREADABLE.search(raw)), 'regions': [],
                 'regions_known': True, 'page_is_region': False, 'page_blank': False}
        if native:
            try:
                draft['image_xrefs'] = [i[0] for i in page.get_images(full=True)]
            except Exception:
                draft['images_listed'] = False
        else:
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
            image_text = self._with_own_text(image_text, self._regions_text(draft))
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
            ocr_text = self._with_own_text(ocr_text, self._regions_text(draft))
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

    def _regions_text(self, draft: Dict) -> str:
        return "\n".join(filter(None, map(self._region_answer, draft['regions'])))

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

    def _other_regions(self, page: fitz.Page, short: bool) -> List[fitz.Rect]:
        """
        Where the page, as displayed, shows anything besides its own text and
        the straight lines of a table: one box for each group of things that
        touch. Pictures and drawings covering less than LARGE_PICTURE of the
        page between them are taken for logos: a crest on every page must not
        mark a whole report unchecked. Notes always count, and so does a
        drawing on a page with hardly any text of its own.
        """
        log = page.get_bboxlog()
        by_size = [fitz.Rect(box) for kind, box in log if 'im' in kind]
        always, highlights = [], []

        for note in page.annots():
            kind = note.type[0]
            if kind in (fitz.PDF_ANNOT_HIGHLIGHT, fitz.PDF_ANNOT_UNDERLINE,
                        fitz.PDF_ANNOT_SQUIGGLY, fitz.PDF_ANNOT_STRIKE_OUT):
                highlights.append(note.rect + (-2, -2, 2, 2))
            elif kind not in (fitz.PDF_ANNOT_LINK, fitz.PDF_ANNOT_POPUP, fitz.PDF_ANNOT_WIDGET):
                always.append(note.rect)

        if any(kind.endswith('path') for kind, _ in log):
            straight, simple, busy = [], [], []
            for drawing in page.get_drawings():
                if any(drawing['rect'] in mark for mark in highlights):
                    continue
                items = drawing['items']
                (straight if all(_is_straight(item) for item in items)
                 else simple if len(items) <= 8 else busy).append(drawing)
            # A table's lines share a few positions; strokes that make up
            # letters each have their own.
            if len({round(d['rect'].x0) for d in straight}) > 100 or (
                    short and sum(len(d['items']) for d in straight) > 100):
                busy += straight
            # A box with rounded corners is nothing to read. Many loose
            # strokes may be handwriting.
            if short or len(simple) > 20:
                busy += simple
            (always if short else by_size).extend(d['rect'] for d in busy)

        def shown(boxes):
            boxes = [((box + (-1, -1, 1, 1)) * page.rotation_matrix) & page.rect for box in boxes]
            return _groups([box for box in boxes if box.is_valid and not box.is_empty])

        by_size = shown(by_size)
        if sum(abs(box) for box in by_size) < LARGE_PICTURE * abs(page.rect):
            by_size = []
        return _groups(by_size + shown(always))

    @staticmethod
    def _own_words(page: fitz.Page) -> List[fitz.Rect]:
        """
        Where the page's own text is visible, in the order things are drawn.
        Not the invisible text of a searchable scan, nor text a picture covers:
        there the picture is what shows.
        """
        faint = {span['seqno'] for span in page.get_texttrace()
                 if span['type'] == 3 or span.get('opacity', 1) < 0.1}
        log = page.get_bboxlog()
        pictures = [(at, fitz.Rect(box)) for at, (kind, box) in enumerate(log) if 'im' in kind]
        words = []
        for at, (kind, box) in enumerate(log):
            box = fitz.Rect(box)
            if kind in ('fill-text', 'stroke-text') and at not in faint and not any(
                    later > at and box.intersects(picture) for later, picture in pictures):
                words.append(box * page.rotation_matrix)
        return words

    def _region_pictures(self, page: fitz.Page, regions: List[fitz.Rect]) -> List[Image.Image]:
        """Each region as the page displays it, with the page's own words
        painted over in the shade around them."""
        whole = render_page(page, 300)
        scale = 300 / 72

        def pixels(box, grow):
            return (max(0, int(box.x0 * scale) - grow), max(0, int(box.y0 * scale) - grow),
                    min(whole.width, int(box.x1 * scale) + 1 + grow),
                    min(whole.height, int(box.y1 * scale) + 1 + grow))

        for word in self._own_words(page):
            if any(word.intersects(region) for region in regions):
                x0, y0, x1, y1 = pixels(word, 3)
                if x0 < x1 and y0 < y1:
                    spot = np.asarray(whole.crop((x0, y0, x1, y1)))
                    edge = np.concatenate([spot[0], spot[-1], spot[:, 0], spot[:, -1]])
                    whole.paste(tuple(int(c) for c in np.median(edge, axis=0)), (x0, y0, x1, y1))
        return [whole.crop(pixels(region, 0)) for region in regions]

    @staticmethod
    def _looks_blank(image: Image.Image) -> bool:
        """
        Whether a picture is empty paper. Marks count when they stand out from
        the paper's own shade and grain and lie close together, as the strokes
        of a letter do: specks are scattered. In doubt it is not blank.
        """
        try:
            image = image.convert("L")
            if min(image.size) > 40:   # its own border, blurred by drawing it
                image = image.crop((8, 8, image.width - 8, image.height - 8))
            if max(image.size) > 2500:
                image.thumbnail((2500, 2500))
            shades = np.asarray(image, dtype=np.int16)
            if shades.std() > 25:
                return False   # two tones, or a photograph
            away = np.abs(shades - int(np.median(shades)))
            marked = away > min(48, max(8, 4 * float(np.median(away))))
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
