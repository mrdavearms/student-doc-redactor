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


def _is_ruled(item: tuple) -> bool:
    """A rectangle, or a line straight across or down: what tables are drawn
    with. Not one under 8 points both ways: that is a stroke of something."""
    if item[0] == 're':
        return max(item[1].width, item[1].height) >= 8
    if item[0] != 'l':
        return False
    dx, dy = abs(item[1].x - item[2].x), abs(item[1].y - item[2].y)
    return min(dx, dy) < 0.5 and max(dx, dy) >= 8


# The share of a page below which its small pictures and drawings, together,
# are taken for logos. A crest 5 cm square is 4% of an A4 page.
MIN_REGION = 0.05

# Shades out of 255 that may lie between the lightest and darkest of plain paper.
PLAIN_SHADES = 8

# How sure Tesseract must be (0 to 100) of a word that shows a region was read.
SURE_WORD = 60

# Shapes with no letter behind them, except a bullet that starts a line.
_UNREADABLE = re.compile(
    r'[\ufffd\x01-\x08\x0e-\x1f\x7f]|(?!^[\uf0b7\uf0a7\uf0d8\uf0fc]\s)[\ue000-\uf8ff]', re.M)

Word = Tuple[str, float, fitz.Rect]   # text, how sure, where in the picture


def _groups(boxes: List[fitz.Rect]) -> List[fitz.Rect]:
    """One box around each group of boxes that touch, or lie within the space
    between two words or lines (10 points) of each other."""
    groups: List[fitz.Rect] = []
    for box in boxes:
        box = fitz.Rect(box)
        while True:
            near = [g for g in groups if g.intersects(box + (-10, -10, 10, 10))]
            if not near:
                break
            for g in near:
                box |= g
                groups.remove(g)
        groups.append(box)
        if len(groups) > 40:   # scattered bits: one box round them all
            for g in groups:
                box |= g
            groups = [box]
    return groups


def _shown(page: fitz.Page, boxes: Iterable[fitz.Rect]) -> List[fitz.Rect]:
    """The boxes where the page displays them. One point more on each side: a
    stroke has no width of its own."""
    boxes = [((box + (-1, -1, 1, 1)) * page.rotation_matrix) & page.rect for box in boxes]
    return [box for box in boxes if box.is_valid and not box.is_empty]


def _pictures(page: fitz.Page) -> List[fitz.Rect]:
    return _shown(page, [fitz.Rect(box) for kind, box in page.get_bboxlog() if 'im' in kind])


def touching_pictures(page: fitz.Page) -> List[fitz.Rect]:
    """
    The area of every group of pictures that touch, as displayed. A scan stored
    in strips can cut a name across two of them, so detection and removal both
    read the strips together as well.
    """
    pictures = _pictures(page)
    return [area for area in _groups(pictures)
            if sum(picture in area for picture in pictures) > 1]


# These hold only the words stored with them: a highlight, a sticky note, a
# text box, and a plain line or shape. A stamp or a pen stroke can draw words.
_PLAIN_MARKS = (fitz.PDF_ANNOT_UNDERLINE, fitz.PDF_ANNOT_STRIKE_OUT, fitz.PDF_ANNOT_SQUIGGLY,
                fitz.PDF_ANNOT_LINE, fitz.PDF_ANNOT_SQUARE, fitz.PDF_ANNOT_CIRCLE)
_READ_NOTES = (fitz.PDF_ANNOT_HIGHLIGHT, fitz.PDF_ANNOT_TEXT, fitz.PDF_ANNOT_FREE_TEXT,
               *_PLAIN_MARKS)


def note_texts(annot: fitz.Annot) -> List[str]:
    """What a note says, who wrote it and its subject."""
    info = annot.info
    return [t for t in (info.get("content"), info.get("title"), info.get("subject")) if t]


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
        # The words OCR read in each region, by the pixels of the region. None
        # means it was not read.
        self._region_words: Dict[bytes, Optional[List[Word]]] = {}
        self._region_text: Dict[bytes, str] = {}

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
                        # For detection only: OCR of images embedded in a
                        # native page, and what its notes say
                        'image_text': str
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
                'ocr_empty_pages': List[int],
                # Pages with a picture bigger than a logo, read or not
                'picture_pages': List[int]
            }
        """
        result = {
            'pages': {},
            'total_pages': 0,
            'ocr_pages': [],
            'unread_pages': [],
            'unread_image_pages': [],
            'ocr_empty_pages': [],
            'picture_pages': []
        }
        self._image_ocr_cache = {}
        self._region_words, self._region_text = {}, {}

        try:
            with fitz.open(str(pdf_path)) as doc:
                result['total_pages'] = len(doc)

                drafts: List[Dict] = []
                read_pages: Dict[int, Tuple[str, float, List[Word]]] = {}
                with closing(ocr_in_order(self._ocr_jobs(doc, drafts), self._ocr_image)) as answers:
                    for (kind, number), answer in answers:
                        try:
                            text, confidence, words = answer.result()
                        except Exception as e:
                            # Exception type only: the message can quote the file path.
                            where = '' if kind == 'region' else f' {number}'
                            print(f"OCR error on {kind}{where}: {type(e).__name__}")
                            continue
                        if kind == 'page':
                            read_pages[number] = (text, confidence, words)
                        elif kind == 'region':
                            self._region_words[number], self._region_text[number] = words, text
                        else:
                            self._image_ocr_cache[number] = text.strip()

                for page_num, draft in enumerate(drafts, start=1):
                    page_data = self._finish_page(draft, page_num, read_pages.get(page_num))
                    result['pages'][page_num] = page_data

                    if page_data['method'] == 'ocr':
                        result['ocr_pages'].append(page_num)
                    if draft['big_picture']:
                        result['picture_pages'].append(page_num)
                    ocr = read_pages.get(page_num)
                    if page_data['method'] != 'unread' and not self._all_read(
                            draft, ocr and ocr[2]):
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
            whole = None
            if draft['needs_ocr']:
                try:
                    image = render_page(page, 300)  # High DPI for better OCR
                except Exception as e:
                    print(f"OCR error on page {page_num}: {type(e).__name__}")
                else:
                    draft['page_plain'], whole = self._is_plain(image), image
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
            yield from self._region_jobs(page, draft, whole)

    def _region_jobs(self, page: fitz.Page, draft: Dict,
                     whole: Optional[Image.Image]) -> Iterator[Tuple[Tuple, Image.Image]]:
        """
        Find the regions of a page that OCR must answer for, and yield a
        picture of each. `whole` is the page as displayed if it is being
        OCR'd anyway: then its own answer serves for every region.
        """
        try:
            draft['own_words'] = self._visible_words(page)
            regions = self._regions(page)
            if len(regions) > 40 and not whole:
                regions, draft['regions_known'] = [], False   # reported, not read one by one
            together = [] if whole else touching_pictures(page)
            if not regions and not together:
                return
            image = whole or render_page(page, 300)
        except Exception as e:
            print(f"Page parts could not be drawn: {type(e).__name__}")
            draft['regions_known'] = False
            return
        def pixels(region):
            return tuple(round(v * 300 / 72) for v in region)

        # One picture over at least half of the page is a scan, whatever text
        # of its own the page has too, such as a stamped page number.
        draft['scans'] = [pixels(picture) for picture in _pictures(page)
                          if 2 * abs(picture) >= abs(page.rect)]
        for number, region in enumerate(regions + together):
            spot = pixels(region)
            picture = image.crop(spot)
            if self._is_plain(picture):
                continue
            if whole:
                draft['regions'].append((None, spot))
                continue
            # By its pixels, so that a banner on every page is read once.
            key = hashlib.sha256(repr(picture.size).encode() + picture.tobytes()).digest()
            # Read together only for what it says: each must answer for itself.
            draft['read'].append(key)
            if number < len(regions):
                draft['regions'].append((key, spot))
            if key not in self._region_words:
                self._region_words[key] = None
                if self.tesseract_available:
                    yield ('region', key), picture

    @staticmethod
    def _regions(page: fitz.Page) -> List[fitz.Rect]:
        """Where the page, as displayed, shows pictures, each by itself, and
        drawings, in groups."""
        ruled, strokes = [], []
        # A highlight is drawn too: its one colour, with nothing in it.
        marks = [(a.rect + (-1, -1, 1, 1), a.colors['stroke'])
                 for a in page.annots(types=[fitz.PDF_ANNOT_HIGHLIGHT])]
        for drawing in page.get_drawings():
            if drawing['type'] == 'f' and any(
                    drawing['rect'] in box and np.allclose(drawing['fill'], colour)
                    for box, colour in marks if len(colour) == len(drawing['fill'])):
                continue
            if all(_is_ruled(item) for item in drawing['items']):
                ruled += [fitz.Rect(item[1]) if item[0] == 're'
                          else fitz.Rect(item[1], item[2]).normalize() for item in drawing['items']]
            else:
                strokes.append(drawing['rect'])

        def on_edge(dot, box):
            inside = box + (1, 1, -1, -1)
            return (dot + (-1, -1, 1, 1)).intersects(box + (-1, -1, 1, 1)) and not (
                min(box.width, box.height) > 2 and dot in inside)

        # Word marks where a table's lines meet with a dot.
        strokes = [s for s in strokes if max(s.width, s.height) > 2
                   or not any(on_edge(s, box) for box in ruled)]
        # The lines of a table share their positions.
        if max(len({round(r.x0) for r in ruled}), len({round(r.y0) for r in ruled})) > 100:
            strokes += ruled
        regions = _pictures(page) + _groups(_shown(page, strokes))
        least = MIN_REGION * abs(page.rect)
        small = [region for region in regions if abs(region) < least]
        if len(page.get_text().strip()) > 50 and sum(abs(region) for region in small) < least:
            regions = [region for region in regions if region not in small]
        return regions

    @staticmethod
    def _visible_words(page: fitz.Page) -> List[fitz.Rect]:
        """Where the page's own words are, in pixels, except the invisible ones
        of a searchable scan: there the picture is what shows."""
        shown, hidden = [], []
        for span in page.get_texttrace():
            unseen = span['type'] == 3 or span.get('opacity', 1) < 0.1
            (hidden if unseen else shown).append(fitz.Rect(span['bbox']))
        words = []
        for word in page.get_text('words'):
            box = fitz.Rect(word[:4])
            middle = (box.tl + box.br) / 2
            if any(middle in h for h in hidden) and not any(middle in s for s in shown):
                continue
            words.append(box * page.rotation_matrix * fitz.Matrix(300 / 72, 300 / 72))
        return words

    @staticmethod
    def _is_plain(image: Image.Image) -> bool:
        lightest_and_darkest = image.convert("L").getextrema()
        return lightest_and_darkest[1] - lightest_and_darkest[0] <= PLAIN_SHADES

    def _words_not_own(self, draft: Dict, key: Optional[bytes], spot: tuple,
                       page_words: List[Word]) -> List[Word]:
        """What OCR read inside a region, apart from the page's own words:
        reading those again says nothing about the picture."""
        words = page_words if key is None else [
            (text, sure, box + (spot[0], spot[1], spot[0], spot[1]))
            for text, sure, box in self._region_words.get(key) or []]
        return [(text, sure, box) for text, sure, box in words
                if box in fitz.Rect(spot) + (-2, -2, 2, 2)
                and not any(box.intersects(own) for own in draft['own_words'])]

    def _all_read(self, draft: Dict, page_words: Optional[List[Word]]) -> bool:
        """Whether every region gave OCR a word it is sure of. In doubt, no."""
        if not draft['regions_known'] or draft['not_readable']:
            return False
        if any(self._region_words.get(key) is None for key in draft['read']):
            return False   # reading it failed, joined areas included
        if page_words is not None and not page_words and not (
                draft['text'].strip() or draft['page_plain']):
            return False
        if not draft['text'].strip() and not self._mostly_sure(page_words or []):
            return False
        for key, spot in draft['regions']:
            words = self._words_not_own(draft, key, spot, page_words or [])
            if not any(sure >= SURE_WORD and re.search(r'\w', text) for text, sure, _ in words):
                return False
            if spot in draft['scans'] and not self._mostly_sure(words):
                return False
        return True

    @staticmethod
    def _mostly_sure(words: List[Word]) -> bool:
        """
        Whether OCR was sure of at least half the letters it read. A scan the
        wrong way up gives odd letters, and now and then a short word it is
        sure of.
        """
        read = [(len(re.findall(r'\w', text)), sure) for text, sure, _ in words]
        return 2 * sum(n for n, sure in read if sure >= SURE_WORD) >= sum(n for n, _ in read)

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
        try:
            notes, notes_read = _normalise_text(self._note_text(page)), not self._has_other_notes(page)
        except Exception:
            notes, notes_read = "", False
        draft = {'text': text, 'blocks': blocks, 'native': native,
                 'needs_ocr': not native and self.tesseract_available,
                 'image_xrefs': [], 'images_listed': True, 'unread': False,
                 # What _all_read asks about
                 'not_readable': bool(_UNREADABLE.search(raw)) or not notes_read,
                 'notes': notes,
                 'big_picture': self._has_big_picture(page),
                 'regions': [], 'scans': [], 'read': [], 'regions_known': True, 'own_words': [],
                 'page_plain': False}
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
                     ocr: Optional[Tuple[str, float, List[Word]]]) -> Dict:
        """The result for one page. `ocr` is _ocr_image's answer if it was OCR'd."""
        if draft['native']:
            image_text, images_read = self._image_text(draft)
            # All that OCR read, less the lines that are already there.
            known = f"{draft['text'].rstrip()}\n{image_text}".rstrip()
            for key in draft['read']:
                known = self._with_own_text(known, self._region_text.get(key, ''))
            image_text = known[len(draft['text'].rstrip()):].strip()
            image_text = f"{image_text}\n{draft['notes']}".strip()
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
            ocr_text, confidence, _ = ocr
            ocr_text = self._with_own_text(draft['text'], ocr_text)
            return {
                'text': ocr_text,
                'method': 'ocr',
                'confidence': confidence,
                'image_text': draft['notes'],
                'blocks': self._format_ocr_blocks(ocr_text, page_num)
            }

        unread = draft['unread']
        return {
            'text': draft['text'],
            'method': 'unread' if unread else 'native',
            'confidence': 0.0 if unread else 0.5,  # Low confidence
            'image_text': draft['notes'],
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
            return len(drawn) <= 100 and all(_is_ruled(item) for item in drawn)
        except Exception:
            return False

    @staticmethod
    def _has_other_notes(page: fitz.Page) -> bool:
        """Whether anything is added on top of the page but form fields, links
        and the notes whose words _note_text gives. A line or box that brings
        its own font or picture draws more than a line or box."""
        return any(kind not in (fitz.PDF_ANNOT_WIDGET, fitz.PDF_ANNOT_LINK,
                                fitz.PDF_ANNOT_POPUP, *_READ_NOTES)
                   or kind in _PLAIN_MARKS and any(
                       page.parent.xref_get_key(xref, f"AP/N/Resources/{key}")[0] != "null"
                       for key in ("Font", "XObject"))
                   for xref, kind, *_ in page.annot_xrefs())

    @staticmethod
    def _note_text(page: fitz.Page) -> str:
        """What the page's notes say, one line each. page.get_text() gives a
        text box, but not a sticky note or who wrote it."""
        return "\n".join(text for note in page.annots(types=_READ_NOTES)
                         for text in note_texts(note))

    @staticmethod
    def _has_big_picture(page: fitz.Page) -> bool:
        """Whether a picture, or pictures side by side, are more than a logo."""
        try:
            return any(abs(area) >= MIN_REGION * abs(page.rect)
                       for area in _groups(_pictures(page)))
        except Exception:
            return True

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

    def _ocr_image(self, img: Image.Image) -> Tuple[str, float, List[Word]]:
        """
        OCR a PIL image, preserving line structure. Returns (text, confidence, words).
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
        words: List[Word] = []
        for i, word in enumerate(ocr_data['text']):
            if int(ocr_data['conf'][i]) < 0 or not str(word).strip():
                continue
            conf = int(ocr_data['conf'][i])
            if conf > 0:
                confidences.append(conf)
            if 'left' in ocr_data:
                x, y = ocr_data['left'][i], ocr_data['top'][i]
                words.append((str(word), conf, fitz.Rect(
                    x, y, x + ocr_data['width'][i], y + ocr_data['height'][i])))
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

        return text, confidence, words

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
