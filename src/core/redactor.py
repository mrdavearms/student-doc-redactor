"""
Redaction Engine
Permanently redacts PII from PDFs by removing underlying text and adding black boxes.
Supports both text-layer redaction and OCR-based image redaction for scanned pages.
"""

import hashlib
import io
import os
import re
import unicodedata
from bisect import bisect_right
from contextlib import closing
from itertools import accumulate
from urllib.parse import unquote
import fitz  # PyMuPDF
import numpy as np
from pathlib import Path
from typing import Callable, Iterator, List, Dict, Optional, Sequence, Set, Tuple, Union
from dataclasses import dataclass
from PIL import Image, ImageDraw
import pytesseract

from case_rules import EXACT, NOT_LOWERCASE, case_allows, case_mode, name_pattern, spaced_letters
from common_words import COMMON_WORDS
import form_fields
from number_forms import number_core, number_pattern
from filename_pii import strip_pii_from_filename  # noqa: F401 (de-identify service imports it from here)
from text_extractor import (OCR_TIMEOUT_SECONDS, note_texts, ocr_in_order, ocr_workers,
                            render_page, tesseract_answers, touching_pictures)


def is_same_file(a: Path, b: Path) -> bool:
    """
    True when two paths point at the same file on disk.

    Uses os.path.samefile when both exist — that handles symlinks, hard links,
    and the case-insensitive filesystems this app ships on (macOS, Windows),
    which a plain string or resolve() comparison would miss. Falls back to
    comparing resolved paths when the output does not exist yet.
    """
    try:
        if a.exists() and b.exists():
            return os.path.samefile(str(a), str(b))
    except OSError:
        pass
    return a.resolve() == b.resolve()


def folder_holds(outer: Path, inner: Path) -> bool:
    """
    True when `inner` is `outer` or lies anywhere beneath it.

    Compares `outer` with `inner` and each of its parents using
    os.path.samefile, so symlinks and case-insensitive file systems are
    handled. Fails CLOSED: an ancestor that cannot be compared is skipped, and
    if `inner` itself cannot be compared the answer is True, so an error never
    shows "safe". A missing `outer` holds nothing, so it is False.
    """
    if not outer.exists():
        return False
    # Absolute WITHOUT collapsing "..": the OS applies ".." after following
    # symlinks, and a lexical collapse would judge the wrong ancestor chain.
    inner = Path(inner)
    if not inner.is_absolute():
        inner = Path.cwd() / inner
    try:
        if os.path.samefile(str(outer), str(inner)):
            return True
    except OSError:
        return True
    # The ancestors are walked on the RESOLVED path: the lexical parents of
    # "<out>/link/../src" include "<out>", which is not a real ancestor.
    try:
        resolved = inner.resolve(strict=False)
    except (OSError, RuntimeError):
        return True
    for candidate in (resolved, *resolved.parents):
        try:
            if os.path.samefile(str(outer), str(candidate)):
                return True
        except OSError:
            continue
    return False


# Zone redaction fractions — fraction of page height to blank
HEADER_ZONE_FRACTION = 0.12   # top 12%
FOOTER_ZONE_FRACTION = 0.08   # bottom 8%

# Second-pass image blanking under text-layer redactions (rule 11a). On a
# searchable scan the printed glyphs can be taller than the invisible OCR
# text box, so the image pixels are blanked over a wider band than the text.
IMAGE_BLANK_VPAD_RATIO = 0.2  # added above AND below, x the rect's height
IMAGE_BLANK_HPAD_PT = 2.0     # added each side, in points

# What the scanned-page redaction and verify_redaction_ocr render at, and how
# much finer a stored image may be before the render counts as losing detail.
RENDER_DPI = 300
RENDER_SLACK = 1.1


@dataclass
class RedactionItem:
    """Represents an item to be redacted"""
    page_num: int
    text: str
    bbox: Tuple[float, float, float, float] = None  # (x0, y0, x1, y1)


def _levenshtein(a: str, b: str) -> int:
    """
    Standard edit distance (insertions, deletions, substitutions).
    Used to tolerate common single-character OCR misreads (e.g. Tesseract
    reading "Sarah" as "Sarnh") when matching OCR'd words against PII.
    """
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)

    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        curr = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            curr[j] = min(
                prev[j] + 1,               # deletion
                curr[j - 1] + 1,           # insertion
                prev[j - 1] + (ca != cb),  # substitution
            )
        prev = curr
    return prev[-1]


def fuzzy_word_match(ocr_clean: str, pii_lower: str) -> bool:
    """
    Whether an OCR-read word is likely the same as a PII word, tolerating
    common OCR misreads. Only ever applies to alphabetic PII of 5+
    characters — never to emails/URLs/numeric PII (the exact-substring
    branch already handles those), and never to short words where a
    1-character tolerance would risk matching an unrelated word.

    Module-level so de-identification verification applies the identical
    tolerance rule rather than restating the thresholds.
    """
    if not pii_lower.isalpha() or len(pii_lower) < 5:
        return False
    if abs(len(ocr_clean) - len(pii_lower)) > 2:
        return False
    max_distance = 1 if len(pii_lower) <= 7 else 2
    return _levenshtein(ocr_clean, pii_lower) <= max_distance


# Whitespace or any hyphen/dash variant — used to split PII into tokens and to
# join them when searching, so a name that OCR renders as "Smith - Jones" or
# "sarah-williams" is still recognised as visible.
_PII_SEP = r"[\s\-‐-―−]"

# A number in a PDF content stream: "595", "-.5", "841.6371".
_PDF_NUMBER = re.compile(rb"[+-]?(?:\d+\.?\d*|\.\d+)")

# Annotation types that carry a payload the page render does not show. Any of
# these on a page is deleted outright: the payload can hold the original text.
_EMBEDDING_ANNOT_TYPES = {
    fitz.PDF_ANNOT_FILE_ATTACHMENT,
    fitz.PDF_ANNOT_SOUND,
    fitz.PDF_ANNOT_MOVIE,
    fitz.PDF_ANNOT_RICH_MEDIA,
    fitz.PDF_ANNOT_3D,
    fitz.PDF_ANNOT_SCREEN,
}


# Straight and curly quotes are the same character for matching. Detection
# normalises the page text to straight ones and reports "O'Brien", but Word
# writes "O’Brien" (U+2019) into the PDF, and that is what search_for, the OCR
# word list and the verifiers see (rule 9).
_QUOTES = {'\u2018': "'", '\u2019': "'", '\u201c': '"', '\u201d': '"'}

# Characters whose Unicode decomposition carries one of these tags are another
# drawing of ordinary letters or digits: the "fi" ligature, full-width text.
# Superscripts are left out on purpose: "Li²" is Li with a footnote, not "Li2".
_SAME_LETTER_TAGS = ('<compat>', '<wide>', '<narrow>', '<font>')


def _plain_char(c: str, everything: bool) -> str:
    if c < '\x80':
        return c
    if c in _QUOTES:
        return _QUOTES[c]
    if everything:
        return unicodedata.normalize('NFKC', c)
    if unicodedata.decomposition(c).startswith(_SAME_LETTER_TAGS):
        plain = unicodedata.normalize('NFKC', c)
        if plain.isalnum():
            return plain
    return c


def _fold(text: str, separate: bool = False,
          everything: bool = False) -> Tuple[str, List[Tuple[int, int]]]:
    """
    `text` as a reader sees it, and for every character of the result the
    (start, end) it came from in `text`.

    Accents are composed ("e" + combining mark is "ë"), ligatures spelled out,
    and invisible characters dropped, a soft hyphen together with the line
    break after it. With `separate`, invisible characters divide words and
    accents stay apart instead. `everything` applies full NFKC, as detection
    does to the text it reads.
    """
    out: List[str] = []
    source: List[Tuple[int, int]] = []
    i, n = 0, len(text)
    while i < n:
        c, j = text[i], i + 1
        if c >= '\x80' and unicodedata.category(c) == 'Cf':
            if separate:
                out.append('-' if c == '\u00ad' else ' ')
                source.append((i, j))
            elif c == '\u00ad':
                line_break = re.compile(r'[^\S\n]*\n').match(text, j)
                j = line_break.end() if line_break else j
            i = j
            continue
        while not separate and j < n and text[j] >= '\x80' and unicodedata.combining(text[j]):
            j += 1
        plain = _plain_char(c, everything)
        if j > i + 1:
            plain = unicodedata.normalize('NFC', plain + text[i + 1:j])
        out.extend(plain)
        source.extend([(i, j)] * len(plain))
        i = j
    return ''.join(out), source


def _fold_text(text: str) -> str:
    """See _fold. Kept in this file until the engine has one shared version."""
    return text if text.isascii() else _fold(text)[0]


class _Readings:
    """
    The ways one text can be read, for matching names against it.

    A soft hyphen is invisible inside "Quill\u00adfeather", but many fonts also
    store the printed hyphen of "Smith-Jones" as one, so both readings count:
    a name found in any reading is there. Build it once per page, not once per
    name.
    """

    def __init__(self, text: str):
        self.views: List[Tuple[str, Optional[List[Tuple[int, int]]]]] = []
        if text.isascii():
            self.views.append((text, None))
            return
        seen = set()
        for options in ({}, {'separate': True}, {'everything': True}):
            view, source = _fold(text, **options)
            if view not in seen:
                seen.add(view)
                self.views.append((view, source))


def _pad_redaction_rect(rect: fitz.Rect, sideways: bool = False) -> fitz.Rect:
    """
    Pad a text search rect sideways, and pull it IN vertically. For text that
    runs up or down the page (`sideways`) it is the other way round.

    search_for returns the font's full line box, which at single spacing
    already overlaps the boxes of the lines above and below. Padding it by a
    point in every direction made apply_redactions delete letters from those
    neighbouring lines ("Her reading is at level 22." became "Her rea" /
    "at level 22."). Shrinking the box by up to 2pt top and bottom still covers
    the name's own glyphs — they fill most of the box — but no longer reaches
    into the next line.
    """
    if sideways:
        dx = min(2.0, rect.width * 0.2)
        return fitz.Rect(rect.x0 + dx, rect.y0 - 1, rect.x1 - dx, rect.y1 + 1)
    dy = min(2.0, rect.height * 0.2)
    return fitz.Rect(rect.x0 - 1, rect.y0 + dy, rect.x1 + 1, rect.y1 - dy)


def _widen_for_image(rect: fitz.Rect, page: fitz.Page) -> fitz.Rect:
    """
    The band of image pixels to blank under one text-layer redaction.

    _pad_redaction_rect pulls the box IN vertically so neighbouring text lines
    keep their letters. Image pixels have no such neighbour problem when the
    second pass touches images only, so this band reaches a little further:
    a fifth of the box's height above and below (enough for descenders, not
    enough to reach the neighbouring scan line), and a couple of points each
    side.

    "Above and below" means as the page is DISPLAYED. `rect` is in unrotated
    coordinates, and on a /Rotate 90 or 270 page the line runs along unrotated
    y, so the padding is worked out on the displayed rect and mapped back.
    """
    shown = rect * page.rotation_matrix
    dy = shown.height * IMAGE_BLANK_VPAD_RATIO
    shown = fitz.Rect(shown.x0 - IMAGE_BLANK_HPAD_PT, shown.y0 - dy,
                      shown.x1 + IMAGE_BLANK_HPAD_PT, shown.y1 + dy)
    return shown * page.derotation_matrix


def _is_case_sensitive_pii(pii_text: str) -> bool:
    """
    Two-letter PII ("Do", "Li", "Jo") must match exactly as written, so the
    surname Do is never confused with the verb "do". The rule lives in
    case_rules.case_mode — detection, redaction and verification must all
    agree on this or a correctly redacted file quarantines itself.
    """
    return case_mode(pii_text) == EXACT


def _name_spans(pii_text: str, haystack: Union[str, _Readings],
                any_case: bool = False) -> Iterator[Tuple[int, int]]:
    """Where _pii_visible_in_text finds the name: (start, end) in the text as given."""
    pii = _fold_text(pii_text.strip())
    exact = _is_case_sensitive_pii(pii) and not any_case
    tokens = tuple(t for t in re.split(_PII_SEP + r"+", pii) if t)
    if not tokens:
        return
    pattern = name_pattern(tokens, _PII_SEP + "*", tail="(?:['’]s)?")
    # A number in any spacing, and always exactly as it was selected.
    number = number_pattern(pii)
    if number:
        pattern = f"{number}|{pattern}"
    if isinstance(haystack, str):
        haystack = _Readings(haystack)
    for view, source in haystack.views:
        for hit in re.finditer(pattern, view, 0 if exact else re.IGNORECASE):
            if any_case or case_allows(pii, hit.group()):
                start, end = hit.span()
                yield (start, end) if source is None else (
                    source[start][0], source[end - 1][1])


def _pii_visible_in_text(pii_text: str, haystack: Union[str, _Readings],
                         any_case: bool = False) -> bool:
    """
    Whole-word visibility check used by every verification path, and by the
    text-layer redaction (_queue_missed_names), so the two cannot disagree.

    Substring checks caused false quarantines: after correctly redacting
    "Ann", the word "Annual" elsewhere made verification report the PII as
    still visible. This helper requires the PII to appear as (a) whole
    word(s) — not embedded inside a longer alphanumeric run — while still
    catching possessives ("Ann's") and multi-word PII that OCR wrapped,
    hyphenated, or ran together, and every way a PDF can store the same
    letters (_Readings).

    Args:
        pii_text: The redacted PII string (any case).
        haystack: The text to search, in its ORIGINAL case. Matching follows
            case_rules: case-insensitive, except that two-letter PII must
            match as written and a name that is also an ordinary word
            ("Young") does not match in all lowercase. That is why the caller
            must not lowercase it first. Pass a _Readings to check many names
            against one text.
        any_case: Ignore the case rule entirely. Only for checking that a
            label contains no name in ANY case (sanitise_custom_role).
    """
    return any(True for _ in _name_spans(pii_text, haystack, any_case))


def may_be_spelt_out(texts: List[str], text: str) -> bool:
    """
    Whether a selected name may stand in the text in a way _name_spans leaves
    alone, because it cannot tell. A person has to look:

    - spaced letters with another beside them: "A N N B". Not an ordinary
      word such as "A N N U A L", and not part of a selected name found whole.
    - a name cut over two lines or form boxes without a hyphen, the first
      holding nothing else: "Zo", "rro".
    """
    names = {t: "".join(re.split(_PII_SEP + "+", _fold_text(t.strip()))) for t in texts}
    names = {t: whole for t, whole in names.items() if len(whole) >= 3 and whole[0].isalpha()}
    runs = ends = found = None
    for name, whole in names.items():
        loose = rf"(?<![A-Za-z0-9]){spaced_letters(whole)}(?![A-Za-z0-9])"
        for hit in re.finditer(loose, text, re.IGNORECASE):
            if found is None:
                # Lists to look a place up in: a page can hold thousands.
                found = sorted(span for t in names for span in _name_spans(t, text))
                furthest = list(accumulate((b for _, b in found), max))
                runs = list(re.finditer(r"(?<!\S)\S(?!\S)(?:\s\S(?!\S))*", text))
                ends = [run.end() for run in runs]
            at = bisect_right(ends, hit.start())
            word = runs[at].group() if at < len(runs) else ""
            before = bisect_right(found, (hit.start(), len(text)))
            if (case_allows(name, hit.group())
                    and not (before and furthest[before - 1] >= hit.end())
                    and "".join(word.split()).lower() not in COMMON_WORDS):
                return True

    lines = [line.strip() for line in text.split("\n") if line.strip()]
    for i, first in enumerate(lines):
        start = "".join(re.split(_PII_SEP + "+", _fold_text(first))).lower()
        for name, whole in names.items():
            if not start or len(start) >= len(whole) or not whole.lower().startswith(start):
                continue
            for n in range(2, 5):
                parts = lines[i:i + n]
                if any(a == 0 and b > len("".join(parts[:-1]))
                       for a, b in _name_spans(name, "".join(parts))):
                    if not _pii_visible_in_text(name, "\n".join(parts)):
                        return True
                    break
    return False


def _visible_names(texts: List[str], haystack: str) -> List[str]:
    """Which of the selected texts (two characters or more) can be read there."""
    readings = _Readings(haystack)
    return [t for t in texts
            if len(t.strip()) >= 2 and _pii_visible_in_text(t, readings)]


def match_key(text: str) -> str:
    """One key for texts every matcher treats alike: "Li" and "LI" are two
    texts (rule 7), "Zorro" and "ZORRO" one, and so is a number however it is
    spaced."""
    folded = _fold_text(text.strip())
    if number_core(folded):
        return number_core(folded)
    return folded if case_mode(folded) == EXACT else folded.lower()


# How the text layer is read for matching. The same for removal and for the
# check, so what one sees the other does.
_TEXT_FLAGS = fitz.TEXT_PRESERVE_WHITESPACE | fitz.TEXT_PRESERVE_LIGATURES


def _field_holds(texts: List[str], strings: List[str]) -> bool:
    """
    Whether any string a form field keeps contains any selected text.

    The ONE rule for form fields: _delete_pii_widgets deletes by it and
    verify_no_hidden_residue checks by it, so a field it clears cannot be
    reported. Any case, as in all Stage 5 cleanup (rule 7a's exception:
    over-removal only), but whole words, so "Joe" keeps a field saying
    "Joelle". Apostrophes, line breaks, runs of spaces, hyphens and
    underscores are read as in _pii_visible_in_text.

    An item of several words is also held by a string with all of them, in any
    order: "Quillfeather, Zachary" holds "Zachary Quillfeather". A word given
    twice must be there twice, and words are never put together from two
    strings. Form fields only: they hold answers, where page text is prose.
    """
    def plain(text):
        return _fold_text(unicodedata.normalize('NFKC', text)).replace('_', ' ')
    selected = [plain(t) for t in texts]
    several = [words for words in (
        form_fields.word_counts(t) for t in selected if len(t.split()) > 1)
        if words.total() > 1]
    for h in (plain(s) for s in strings if s):
        if any(_pii_visible_in_text(t, h, any_case=True) for t in selected):
            return True
        if several:
            held = form_fields.word_counts(h)
            if any(words <= held for words in several):
                return True
    return False


def _kept_beside_the_page(pii_text: str, text: str) -> bool:
    """
    Whether a link, note or bookmark holds the text. In any case, and inside a
    longer word too: over-removal is accepted there (rule 7a). Then every form
    the checks know, such as "Quill7B" or "Q u i l l".
    """
    return (_fold_text(pii_text).lower() in _fold_text(text).lower()
            or len(pii_text.strip()) >= 2 and _pii_visible_in_text(pii_text, text, any_case=True))


def _number_inline_notes(doc: fitz.Document) -> None:
    """Give links and notes written inside their page an object of their own:
    PyMuPDF can neither change nor delete one that has none."""
    m = fitz.mupdf
    pdf = m.pdf_document_from_fz_document(doc.this)
    for page in doc:
        notes = m.pdf_dict_gets(m.pdf_lookup_page_obj(pdf, page.number), "Annots")
        for i in range(m.pdf_array_len(notes)):
            note = m.pdf_array_get(notes, i)
            if m.pdf_is_dict(note) and not m.pdf_is_indirect(note):
                m.pdf_array_put(notes, i, m.pdf_add_object(pdf, note))


def _link_targets(link: dict) -> List[str]:
    """Where a link goes: as written, as read ("Zo%C3%AB" is "Zoë"), and with
    spaces for the signs an address has instead ("Ann+Zorro", "ann_zorro")."""
    written = [link[k] for k in ("uri", "file", "nameddest", "name", "to")
               if isinstance(link.get(k), str) and link[k]]
    read = [*written, *map(unquote, written)]
    return list(dict.fromkeys([*read, *(re.sub(r"[+_./]+", " ", t) for t in read)]))


def _ocr_words(img: Image.Image) -> list:
    """Every word Tesseract reads, as (text, (x0, y0, x1, y1)) in pixels."""
    ocr_data = pytesseract.image_to_data(
        img, output_type=pytesseract.Output.DICT, timeout=OCR_TIMEOUT_SECONDS)
    ocr_words = []
    for i in range(len(ocr_data['text'])):
        word = ocr_data['text'][i].strip()
        if not word:
            continue
        x = ocr_data['left'][i]
        y = ocr_data['top'][i]
        w = ocr_data['width'][i]
        h = ocr_data['height'][i]
        ocr_words.append((word, (x, y, x + w, y + h)))
    return ocr_words


def _plain_words(text: str) -> List[str]:
    """The words of an item or of a reading, to compare: no case, no 's."""
    return re.findall(r"\w+", re.sub(r"'s\b", "", _fold_text(text).lower()))


def _may_be(own: List[str], read: List[str], ticked: Set[str]) -> bool:
    """
    Whether covered words count as removing an item: they hold its own words
    in a row, or are near misses that are no other ticked word. "Smith" is
    covered for "Smyth" too, but with both ticked it is no sign of "Smyth".
    """
    return (any(read[i:i + len(own)] == own for i in range(len(read)))
            or not any(word in ticked and word not in own for word in read))


def _ocr_text(img: Image.Image) -> str:
    return pytesseract.image_to_string(img, timeout=OCR_TIMEOUT_SECONDS)


OnPage = Optional[Callable[[int, int], None]]


def _report_page(on_page: OnPage, page_num: int, page_count: int) -> None:
    """Progress is for show: a callback that fails must not fail the document."""
    if on_page is not None:
        try:
            on_page(page_num, page_count)
        except Exception:
            pass


class _ReadAhead:
    """
    OCR of the pictures redaction is about to ask for, done side by side.

    Redaction changes the document as it goes, so an early answer is a guess
    about a picture that may have changed since. It is used only if the picture
    asked about is pixel for pixel the one that was read; otherwise the caller
    reads it there and then, as if this class did not exist.

    fetch(key) returns a picture and runs on the calling thread.
    """

    def __init__(self, keys: list, fetch: Callable[[object], Image.Image], on_close=None):
        self._keys = set(keys)
        self._digests: Dict[object, Optional[bytes]] = {}
        self._ready: dict = {}
        self._on_close = on_close
        self._answers = ocr_in_order(self._jobs(keys, fetch), _ocr_words)

    @staticmethod
    def _digest(img: Image.Image) -> bytes:
        return hashlib.sha256(f"{img.mode} {img.size}".encode() + img.tobytes()).digest()

    def _jobs(self, keys, fetch) -> Iterator[Tuple[object, Image.Image]]:
        for key in keys:
            try:
                image = fetch(key)
                self._digests[key] = self._digest(image)
            except Exception:
                self._digests[key] = None   # the caller will meet it itself
                continue
            yield key, image

    def words(self, key, img: Image.Image) -> list:
        if key in self._keys:
            # Keys are asked for in the order given; skipped ones are dropped.
            while key not in self._ready and self._digests.get(key, b"") is not None:
                found = next(self._answers, None)
                if found is None:
                    break
                self._ready = {found[0]: found[1]}
            answer = self._ready.pop(key, None)
            if answer is not None and self._digests[key] == self._digest(img):
                return answer.result()
        return _ocr_words(img)

    def close(self) -> None:
        self._answers.close()
        if self._on_close is not None:
            self._on_close()
            self._on_close = None


class PDFRedactor:
    """Handles permanent redaction of PDF documents"""

    def __init__(self):
        # Memoised Tesseract availability — the check shells out to
        # `tesseract --version` (~57ms), and Stage 2 asks once per page.
        self._tesseract_ok = None
        # For the last document: the pages something was removed from for each
        # match_key; the selected texts found nowhere at all; and the
        # (page, match_key) pairs of items not found on their own page.
        self._matched: Dict[str, set] = {}
        self._found: List[str] = []   # found on this page, box not yet applied
        self.unmatched_texts: List[str] = []
        self.unmatched_places: set = set()

    def redact_pdf(self, input_pdf: Path, output_pdf: Path, redaction_items: List[RedactionItem], redact_header_footer: bool = False, on_page: OnPage = None) -> Tuple[bool, str]:
        """
        Create a redacted copy of a PDF

        Args:
            input_pdf: Path to source PDF
            output_pdf: Path to save redacted PDF
            redaction_items: List of items to redact
            on_page: Called with (page number from 1, page count) as each page
                is started

        Returns:
            Tuple of (success, message)
        """
        doc = None
        ahead = None
        self._matched = {}
        self._found = []
        self.unmatched_texts = []
        self.unmatched_places = set()
        try:
            doc = fitz.open(str(input_pdf))
            _number_inline_notes(doc)

            # Read before anything is changed: a name covered in part can no
            # longer be found. Applied after Stage 2, with what that finds.
            across = {page.number: self._boxes_across_pictures(page, redaction_items)
                      for page in doc} if redaction_items else {}

            # ── Stage 0: Zone redaction (header/footer blanking) ──
            # Runs on EVERY page, not just pages with detected PII.
            if redact_header_footer:
                for page in doc:
                    self._redact_zones(page)

            # Every selected text is redacted on EVERY page, not only the page
            # it was detected on. Detection is per page, and the NER engine
            # can tag "P. Raman" on page 2 while missing "Ms Priya Raman" on
            # page 1 — but verification (rightly) checks the whole document,
            # so a per-page redaction quarantined the file as UNVERIFIED with
            # the name still readable on page 1. Once the user has said a
            # string is PII, it is PII wherever it appears. bbox-anchored items
            # (precise coordinates) are still applied on their own page.
            pages_with_items = set()
            bbox_items_by_page: Dict[int, List[RedactionItem]] = {}
            search_texts: List[str] = []
            seen_texts = set()
            for item in redaction_items:
                pages_with_items.add(item.page_num)
                if item.bbox:
                    bbox_items_by_page.setdefault(item.page_num, []).append(item)
                text = item.text.strip()
                # Each spelling of a number: it is also matched as written.
                key = (match_key(text), number_core(text) and text)
                if text and key not in seen_texts:
                    seen_texts.add(key)
                    search_texts.append(text)

            ocr_redacted_count = 0
            image_redacted_count = 0
            all_redacted_texts = set(item.text for item in redaction_items)
            ocr_handled_pages = set()
            # Not after zone blanking: it has already redrawn the scanned pages.
            if not redact_header_footer:
                ahead = self._scanned_pages_ahead(input_pdf, pages_with_items)
            for page in (doc if redaction_items else []):
                page_num = page.number + 1
                _report_page(on_page, page_num, len(doc))

                if self._is_image_only_page(page):
                    # Image-only pages with no detections are covered by the
                    # Stage 2 embedded-image scan below, with the same full
                    # item list — no need to rasterise them here.
                    if page_num not in pages_with_items:
                        continue
                    # Image-only page: render → OCR → draw black rects on image → replace page
                    ocr_hits = self._redact_ocr_page(page, redaction_items, ahead)
                    ocr_redacted_count += ocr_hits
                    # This page's whole content was just rendered and OCR'd at
                    # 300 DPI — Stage 2 would only re-OCR the same pixels.
                    # Unless nothing was found and the stored picture holds
                    # more than the render shows: the residue check will read
                    # it, so Stage 2 must have had its turn first.
                    if ocr_hits or self._render_shows_the_page_image(page):
                        ocr_handled_pages.add(page.number)
                    # No apply_redactions needed — _redact_ocr_page replaces the page image directly
                else:
                    # Text-layer page: standard redaction
                    for item in bbox_items_by_page.get(page_num, []):
                        # We have precise coordinates - use them
                        self._redact_bbox(page, item.bbox)
                        self._found.append(item.text)
                    for text in search_texts:
                        # Search for text and redact all instances
                        self._redact_text_search(page, text)
                    self._queue_missed_names(page, search_texts)

                    # Apply all redactions on this page (a no-op when the
                    # searches found nothing here). IMAGE_PIXELS blanks the
                    # image pixels under each box: on a searchable scan the
                    # black box alone only covers the name, and the name stays
                    # recoverable from the image bytes. Never IMAGE_REMOVE.
                    self._settle(page, self._apply_queued(page))
                    # Taking a word out can bring the two around it together
                    # as a selected name, which the check would then find.
                    for _ in range(3):
                        if not self._queue_missed_names(
                                page, search_texts, leave=self._annotation_rects(page)):
                            break
                        self._settle(page, self._apply_queued(page))
                    self._settle(page, False)
            if ahead is not None:
                ahead.close()
                ahead = None

            # ── Stage 2: Embedded-image OCR scan ──
            # Runs on EVERY page with the full document-level item list, so an
            # image containing PII on a page with no text-layer detections is
            # still scanned. Pages already handled by _redact_ocr_page are
            # skipped, and OCR results are cached per image xref, so repeated
            # letterheads are read once per document rather than once per page.
            if redaction_items:
                ocr_cache: dict = {}
                ahead = self._embedded_images_ahead(doc, ocr_handled_pages)
                started = {"ahead": ahead} if ahead is not None else {}
                for page in doc:
                    if page.number not in ocr_handled_pages:
                        image_redacted_count += self._redact_embedded_images(
                            page, redaction_items, ocr_cache=ocr_cache, **started
                        )
                    # On a page replaced by its picture too: that has the same
                    # size and rotation, so the boxes still fit.
                    boxes, self._found = across[page.number]
                    for box in boxes:
                        page.add_redact_annot(box, fill=(0, 0, 0))
                    applied = bool(boxes) and self._apply_queued(page)
                    self._settle(page, applied)
                    if applied:
                        image_redacted_count += len(boxes)
                if ahead is not None:
                    ahead.close()
                    ahead = None

            # ── Stage 4: Signature image detection ──
            # Runs on EVERY page, not just pages with detected PII.
            signature_count = 0
            for page in doc:
                signature_count += self._redact_signature_images(page)

            # ── Stage 5: Cleanup ALL pages — widgets, links, and annotations ──
            # Runs on EVERY page to catch PII in form fields, link URIs,
            # and annotation text on pages without detected PII items.
            all_texts_list = list(all_redacted_texts)
            # The form is read from the source: no stage above changes a
            # field, and reading it needs a handle of its own.
            with fitz.open(str(input_pdf)) as reader:
                if all_texts_list and form_fields.has_inline_fields(reader):
                    raise RuntimeError(
                        "the form in this PDF is stored in a way that cannot be checked")
                form = form_fields.read_form(reader)
                for page in doc:
                    self._delete_pii_widgets(page, all_texts_list, form)
                    self._delete_pii_links(page, all_texts_list)
                    self._delete_pii_annotations(page, all_texts_list)

                self._clear_pii_fields(doc, all_texts_list, form)
                # Only now: a field counts once it has been removed.
                self._note_unmatched(redaction_items, reader, form, redact_header_footer)

            # ── Stage 6: Bookmarks ──
            self._redact_bookmarks(doc, all_texts_list)

            # Strip metadata before saving
            self._strip_metadata(doc)

            # Save redacted document (clean=True removes incremental save data)
            doc.save(str(output_pdf), garbage=4, deflate=True, clean=True)

            return True, f"Successfully redacted {len(redaction_items)} items"

        except Exception as e:
            # Remove any partially-written output so a failed redaction can
            # never leave a file that looks like a successful result.
            #
            # NEVER when the output path IS the source document: PyMuPDF
            # rejects a non-incremental save over the file it opened, and
            # deleting "the output" here would destroy the user's only
            # unredacted original. Callers must not pass input == output, but
            # this is the last line of defence if one does.
            try:
                out = Path(output_pdf)
                if out.exists() and not is_same_file(out, Path(input_pdf)):
                    out.unlink()
            except OSError:
                pass
            return False, f"Error during redaction: {str(e)}"
        finally:
            if ahead is not None:
                ahead.close()
            if doc is not None:
                doc.close()

    def _scanned_pages_ahead(self, input_pdf: Path, page_nums: set) -> Optional[_ReadAhead]:
        """
        Start on the scanned pages _redact_ocr_page will want. None if there is
        nothing to gain. Reads through its own handle on the source, so drawing
        a page early cannot touch the document being redacted.
        """
        if ocr_workers() < 2 or len(page_nums) < 2 or not self._check_tesseract():
            return None
        reader = None
        try:
            reader = fitz.open(str(input_pdf))
            scanned = [page.number + 1 for page in reader
                       if page.number + 1 in page_nums and self._is_image_only_page(page)]
            if len(scanned) > 1:
                self._resolve_tesseract()
                return _ReadAhead(scanned, lambda n: render_page(reader[n - 1], RENDER_DPI),
                                  on_close=reader.close)
        except Exception:
            pass   # only a head start: the real pass reports what is wrong
        if reader is not None:
            reader.close()
        return None

    def _embedded_images_ahead(self, doc: fitz.Document, skip_pages: set) -> Optional[_ReadAhead]:
        """The same for the images _redact_embedded_images will want."""
        if ocr_workers() < 2:
            return None
        try:
            xrefs = list(dict.fromkeys(
                img[0] for page in doc if page.number not in skip_pages
                for img in page.get_images(full=True)))
            if len(xrefs) < 2 or not self._check_tesseract():
                return None
            self._resolve_tesseract()
        except Exception:
            return None
        return _ReadAhead(xrefs, lambda xref: Image.open(
            io.BytesIO(doc.extract_image(xref)['image'])).convert("RGB"))

    @staticmethod
    def _resolve_tesseract() -> None:
        """Point pytesseract at the same Tesseract TextExtractor uses."""
        try:
            from binary_resolver import resolve_tesseract, resolve_tessdata
            tesseract_path = resolve_tesseract()
            if tesseract_path:
                pytesseract.pytesseract.tesseract_cmd = tesseract_path
            tessdata_path = resolve_tessdata()
            if tessdata_path:
                os.environ.setdefault("TESSDATA_PREFIX", tessdata_path)
        except ImportError:
            pass  # binary_resolver not available — use system defaults

    def _note_match(self, text: str, page_num: int) -> None:
        self._matched.setdefault(match_key(text), set()).add(page_num)

    def _settle(self, page: fitz.Page, applied: bool) -> None:
        """Count what was found on a page as removed, if its boxes were applied."""
        found, self._found = self._found, []
        for text in found if applied else ():
            self._note_match(text, page.number + 1)

    def _note_unmatched(self, items: List[RedactionItem], source: fitz.Document,
                        form: Dict[int, form_fields.Field], zones_blanked: bool) -> None:
        """
        Work out which items nothing was removed for, page by page: a name
        found on page 1 says nothing about the one detection saw on page 3.

        Everything counts that took the item off its page: the page's text, a
        picture, a form field, or a header or footer blanked before the search
        began, or a note when the name can be nowhere else. `source` is the untouched original.
        """
        places = {(i.page_num, match_key(i.text)): i.text.strip()
                  for i in items if len(i.text.strip()) >= 2}
        texts = {key: text for (_, key), text in places.items()}

        def missing(page_num):
            """Texts this page could still settle."""
            return [text for key, text in texts.items()
                    if key not in self._matched
                    or ((page_num, key) in places and page_num not in self._matched[key])]

        for page in source:
            page_num = page.number + 1
            left = missing(page_num)
            if not left:
                continue
            for text in self._only_in_notes(left, source, page):
                self._note_match(text, page_num)
            fields = {owner for a in page.annot_xrefs() if a[1] == fitz.PDF_ANNOT_WIDGET
                      for owner in (a[0], *form[a[0]].parents)}
            for text in left:
                if any(_field_holds([text], [*form[f].values, *form[f].labels]) for f in fields):
                    self._note_match(text, page_num)
            if zones_blanked:
                try:
                    self._note_zones(page, missing(page_num), lambda: missing(page_num))
                except Exception:
                    pass   # what could not be looked for stays unmatched

        self.unmatched_places = {
            (page_num, key) for page_num, key in places
            if page_num not in self._matched.get(key, ())}
        # A field can be listed in the form and be on no page.
        self.unmatched_texts = [
            text for key, text in texts.items() if key not in self._matched
            and not any(_field_holds([text], [*f.values, *f.labels]) for f in form.values())]

    @staticmethod
    def _only_in_notes(texts: List[str], source: fitz.Document, page: fitz.Page) -> List[str]:
        """
        The texts a note of this page holds, when the page without its notes
        is nothing but text that does not hold them. A picture or a drawing
        might, so there the warning stays.
        """
        texts = _visible_names(texts, "\n".join(t for a in page.annots() for t in note_texts(a)))
        if not texts:
            return []
        with fitz.open() as bare:
            bare.insert_pdf(source, from_page=page.number, to_page=page.number,
                            annots=False, widgets=False)
            if any(not kind.endswith("text") for kind, _ in bare[0].get_bboxlog()):
                return []
            held = _visible_names(texts, bare[0].get_text(flags=_TEXT_FLAGS))
        return [t for t in texts if t not in held]

    def _note_zones(self, page: fitz.Page, texts: List[str], still_missing) -> None:
        """Note the texts the blanked header and footer of an original page held."""
        for text in _visible_names(texts, page.get_text(flags=_TEXT_FLAGS)):
            self._note_match(text, page.number + 1)
        if not still_missing() or not self._check_tesseract():
            return
        self._resolve_tesseract()
        img = render_page(page, RENDER_DPI)
        for top, bottom in ((0, HEADER_ZONE_FRACTION), (1 - FOOTER_ZONE_FRACTION, 1)):
            zone = img.crop((0, int(img.height * top), img.width, int(img.height * bottom)))
            self._match_and_redact_ocr_words(
                ImageDraw.Draw(zone), _ocr_words(zone),
                [RedactionItem(page.number + 1, t) for t in still_missing()])
            self._settle(page, True)   # the zones are blank already

    @staticmethod
    def has_pictures(pdf_path: Path) -> bool:
        """Whether any page holds a picture. Yes when that cannot be told."""
        try:
            with fitz.open(str(pdf_path)) as doc:
                return any(page.get_image_info() for page in doc)
        except Exception:
            return True

    def _apply_queued(self, page: fitz.Page) -> bool:
        """Carry out the redactions queued on a page. False if none were."""
        redacted_rects = [a.rect for a in page.annots(types=[fitz.PDF_ANNOT_REDACT])]
        self._apply_redactions(page, images=fitz.PDF_REDACT_IMAGE_PIXELS)
        applied = not list(page.annots(types=[fitz.PDF_ANNOT_REDACT]))
        self._blank_image_band(page, redacted_rects)
        return bool(redacted_rects) and applied

    def _blank_image_band(self, page: fitz.Page, redacted_rects: List[fitz.Rect]):
        """
        Second pass for searchable scans: blank a wider band of IMAGE pixels
        under each text-layer redaction (_widen_for_image).

        Printed glyphs are often taller than the invisible OCR text box, so
        the first pass leaves their tops and tails in the scan. This pass
        touches image pixels only — text and line art are left alone, so the
        lines above and below keep every letter (rule 11a) — and draws no
        extra box. It runs only when an image sits under a redaction, so an
        ordinary text page is exactly as the first pass left it.
        """
        if not redacted_rects:
            return
        image_rects = []
        for img in page.get_images(full=True):
            image_rects.extend(page.get_image_rects(img[0]))
        if not any(r.intersects(ir) for r in redacted_rects for ir in image_rects):
            return
        for rect in redacted_rects:
            page.add_redact_annot(_widen_for_image(rect, page), fill=None)
        self._apply_redactions(
            page,
            images=fitz.PDF_REDACT_IMAGE_PIXELS,
            graphics=fitz.PDF_REDACT_LINE_ART_NONE,
            text=fitz.PDF_REDACT_TEXT_NONE,
        )

    @staticmethod
    def _apply_redactions(page: fitz.Page, **kwargs):
        """
        page.apply_redactions with the page's rotation off meanwhile.

        On a page with both a rotation and a crop box, PyMuPDF draws the black
        boxes out of place by the crop's offset: it removes the right text and
        covers the wrong spot, and header zones leave a strip showing.
        """
        rotation = page.rotation
        if rotation:
            page.set_rotation(0)
        try:
            page.apply_redactions(**kwargs)
        finally:
            if rotation:
                page.set_rotation(rotation)

    def _redact_bbox(self, page: fitz.Page, bbox: Tuple[float, float, float, float]):
        """
        Redact a specific bounding box

        Args:
            page: PyMuPDF page object
            bbox: Bounding box coordinates (x0, y0, x1, y1)
        """
        # Create redaction annotation
        rect = _pad_redaction_rect(fitz.Rect(bbox))
        page.add_redact_annot(rect, fill=(0, 0, 0))  # Black fill

    def _redact_text_search(self, page: fitz.Page, text: str):
        """
        Search for text and redact all whole-word instances.

        For texts ≤ 6 characters, each match rect is verified against the page
        word list to avoid partial-word erasure (e.g. 'Ann' inside 'Annual').
        Two-letter texts must also match the page word's case exactly
        (search_for itself is case-insensitive). A name that is also an
        ordinary word gets the same word check at ANY length, since that
        check is where its lowercase uses are declined (case_rules).
        Single characters are skipped entirely.
        """
        text = text.strip()
        if len(text) < 2:
            return

        # search_for is literal about apostrophes, so look for the name with
        # straight AND curly ones. Other ways a page can store the name are
        # _queue_missed_names' job.
        folded = _fold_text(text)
        text_instances = []
        for candidate in dict.fromkeys([text, folded, folded.replace("'", '\u2019')]):
            text_instances.extend(
                page.search_for(candidate, flags=fitz.TEXT_PRESERVE_WHITESPACE)
            )
        if not text_instances:
            return

        if number_core(text):
            return   # _queue_missed_names finds it in any spacing, and whole
        if len(text) <= 6 or case_mode(text) == NOT_LOWERCASE:
            # Short text: verify each rect aligns with a complete word to avoid partial erasure
            word_rects = [(fitz.Rect(w[:4]), w[4]) for w in page.get_text("words")]
            for rect in text_instances:
                if self._is_whole_word_match(rect, text, word_rects):
                    page.add_redact_annot(_pad_redaction_rect(rect), fill=(0, 0, 0))
                    self._found.append(text)
        else:
            self._found.append(text)
            for rect in text_instances:
                page.add_redact_annot(_pad_redaction_rect(rect), fill=(0, 0, 0))

    def _queue_missed_names(self, page: fitz.Page, texts: List[str],
                            leave: Sequence[fitz.Rect] = ()) -> int:
        """
        Queue a redaction over every selected text that _pii_visible_in_text
        finds in the page's own characters and that is not queued already.

        search_for looks for the characters as typed, so it misses a name
        stored another way: "ë" as "e" plus a mark, "fi" as one character, a
        soft hyphen inside a surname, "Smith Jones" for "Smith-Jones". The
        page is matched here exactly as verify_text_layer will match it.

        Args:
            leave: Areas to skip: the text of a form field or a note is not
                removed by a redaction, but with the field or note itself.

        Returns:
            Number of redactions queued.
        """
        found = _visible_names(texts, page.get_text(flags=_TEXT_FLAGS))
        if not found:
            return 0

        characters, boxes = [], []   # a box is (line number, direction, rect)
        for block in page.get_text("rawdict", flags=_TEXT_FLAGS)["blocks"]:
            for number, line in enumerate(block.get("lines", ())):
                for span in line["spans"]:
                    for char in span["chars"]:
                        characters.append(char["c"])
                        boxes.append(((block["number"], number), line["dir"],
                                      fitz.Rect(char["bbox"])))
                characters.append("\n")
                boxes.append(None)
        readings = _Readings("".join(characters))

        done = [a.rect for a in page.annots(types=[fitz.PDF_ANNOT_REDACT])]
        queued = 0
        for text in found:
            for start, end in _name_spans(text, readings):
                pieces: Dict[tuple, fitz.Rect] = {}
                for i in range(start, end):
                    if boxes[i] is None or characters[i].isspace():
                        continue
                    line, direction, rect = boxes[i]
                    middle = fitz.Point((rect.x0 + rect.x1) / 2, (rect.y0 + rect.y1) / 2)
                    if any(middle in r for r in leave):
                        continue
                    self._found.append(text)
                    if any(middle in r for r in done):
                        continue
                    # A slanted line is boxed letter by letter: one box round
                    # all of it would take half the page.
                    slanted = min(abs(direction[0]), abs(direction[1])) > 0.01
                    key = (line, i) if slanted else (line,)
                    sideways = abs(direction[1]) > abs(direction[0])
                    pieces[key + (sideways,)] = (
                        pieces.get(key + (sideways,), fitz.Rect(rect)) | rect)
                for key, rect in pieces.items():
                    rect = _pad_redaction_rect(rect, sideways=key[-1])
                    page.add_redact_annot(rect, fill=(0, 0, 0))
                    done.append(rect)
                    queued += 1
        return queued

    @staticmethod
    def _annotation_rects(page: fitz.Page) -> List[fitz.Rect]:
        """Where the page's form fields and notes are."""
        rects = []
        for xref, *_ in page.annot_xrefs():
            if not xref:
                continue   # written into the page itself; refused in Stage 5
            kind, value = page.parent.xref_get_key(xref, "Rect")
            numbers = [float(n) for n in re.findall(r"-?\d*\.?\d+", value)]
            if kind == "array" and len(numbers) == 4:
                rects.append(fitz.Rect(numbers).normalize() * page.transformation_matrix)
        return [r.normalize() for r in rects]

    def _is_whole_word_match(
        self,
        match_rect: fitz.Rect,
        text: str,
        word_rects: list,
    ) -> bool:
        """
        Return True if match_rect substantially overlaps a word containing
        `text` as a whole word (case-insensitive, except two-letter texts which
        must match as written — see _is_case_sensitive_pii — and a name that
        is also an ordinary word, which must not be all lowercase), optionally
        followed by a possessive suffix ('s / 's). Anything that is not a
        letter or digit is a word break, exactly as in _pii_visible_in_text.

        PyMuPDF splits words on whitespace only, so its words keep quotes,
        brackets and hyphens: Joseph ("Joe") Bloggs yields the word ("Joe"),
        and a heading yields "LONG-TERM". Requiring the whole PyMuPDF word to
        be the name left "Joe" readable in the first, and in the second left
        the surname Long readable where the verifier (rightly) sees it, so the
        document quarantined itself.
        """
        needle = _fold_text(text.strip())
        exact_case = _is_case_sensitive_pii(needle)
        word_pattern = re.compile(
            r"(?<![a-zA-Z0-9])" + re.escape(needle) + r"(?:'s)?(?![a-zA-Z0-9])",
            0 if exact_case else re.IGNORECASE,
        )
        for word_rect, word_text in word_rects:
            word_clean = _fold_text(word_text.strip())
            if any(case_allows(needle, hit.group())
                   for hit in word_pattern.finditer(word_clean)):
                intersection = match_rect & word_rect
                if intersection.is_valid and intersection.get_area() >= 0.7 * match_rect.get_area():
                    return True
        return False

    def _is_image_only_page(self, page: fitz.Page) -> bool:
        """
        Detect whether a page is image-only (scanned/screenshot with no usable text layer).

        Returns True if the page has no meaningful text but contains at least one image.
        """
        words = page.get_text("words")
        images = page.get_images(full=True)
        return len(words) == 0 and len(images) > 0

    def _redact_zones(self, page: fitz.Page):
        """
        Blank header and footer zones on a single page.

        For text-layer pages: adds redaction annotations covering the zone
        rectangles and applies them (text removal + black fill).

        For image-only pages: renders to PIL, draws black rectangles over
        the zone pixel regions, and replaces the page content.
        """
        rect = page.rect
        header_y = rect.height * HEADER_ZONE_FRACTION
        footer_y = rect.height * (1 - FOOTER_ZONE_FRACTION)

        if self._is_image_only_page(page):
            # PIL path — render, paint black rects, replace page image
            dpi = RENDER_DPI
            scale = dpi / 72
            pix = page.get_pixmap(dpi=dpi)
            img = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
            draw = ImageDraw.Draw(img)

            # Header zone (top of image)
            draw.rectangle(
                [0, 0, img.width, int(header_y * scale)],
                fill="black",
            )
            # Footer zone (bottom of image)
            draw.rectangle(
                [0, int(footer_y * scale), img.width, img.height],
                fill="black",
            )

            img_bytes = io.BytesIO()
            img.save(img_bytes, format="PNG")
            img_bytes.seek(0)

            self._replace_page_with_image(page, img_bytes.read())
        else:
            # Text-layer path — PyMuPDF redaction annotations.
            # page.rect is the page as displayed, but annotation rects are in
            # UNROTATED coordinates. On a /Rotate 90 page (what photocopiers
            # emit for landscape scans with a text layer) the unconverted zones
            # left the letterhead alone and blanked two vertical stripes of
            # body text instead. derotation_matrix maps displayed → unrotated.
            header_rect = fitz.Rect(rect.x0, rect.y0, rect.x1, header_y) * page.derotation_matrix
            footer_rect = fitz.Rect(rect.x0, footer_y, rect.x1, rect.y1) * page.derotation_matrix

            page.add_redact_annot(header_rect, fill=(0, 0, 0))
            page.add_redact_annot(footer_rect, fill=(0, 0, 0))
            # IMAGE_PIXELS, not NONE: see the main loop in redact_pdf.
            self._apply_redactions(page, images=fitz.PDF_REDACT_IMAGE_PIXELS)

    @staticmethod
    def _replace_page_with_image(page: fitz.Page, png: bytes) -> None:
        """Make `png` the whole page, leaving no reference to the old scan.

        The page gets its OWN empty resource dictionary first. Dropping only
        the content stream leaves the original image listed in /Resources, and
        editing a dictionary shared with other pages would strip their images.
        """
        page.clean_contents()
        doc = page.parent
        for content_xref in page.get_contents():
            doc.update_stream(content_xref, b"")
        doc.xref_set_key(page.xref, "Resources", "<<>>")
        # `png` is the page as displayed, and insert_image works on the
        # unrotated page, so the picture is turned to match: without that a
        # /Rotate page came out sideways or upside down, and cut off. The
        # rotation is taken off meanwhile because, on a page that also has a
        # crop box, insert_image misplaces the picture while it is on.
        rotation = page.rotation
        page.set_rotation(0)
        page.insert_image(page.rect, stream=png, overlay=True, rotate=rotation)
        page.set_rotation(rotation)

    def _check_tesseract(self) -> bool:
        """Whether Tesseract is installed and accessible (memoised per instance)."""
        if self._tesseract_ok is None:
            self._tesseract_ok = tesseract_answers(
                lambda: pytesseract.get_tesseract_version())
        return self._tesseract_ok

    def _fuzzy_word_match(self, ocr_clean: str, pii_lower: str) -> bool:
        """See module-level fuzzy_word_match()."""
        return fuzzy_word_match(ocr_clean, pii_lower)

    @staticmethod
    def _cover_words(draw: 'ImageDraw.ImageDraw', boxes: list, padding: int) -> None:
        """
        Black out consecutive words, gaps included: one rectangle for each line
        they are on. A single box from the first word to the last misses the
        start of the second line when a name wraps.
        """
        lines: List[list] = []
        for x0, y0, x1, y1 in boxes:
            line = lines[-1] if lines else None
            if line and x0 >= line[0] and line[1] <= (y0 + y1) / 2 <= line[3]:
                line[:] = [line[0], min(line[1], y0), max(line[2], x1), max(line[3], y1)]
            else:
                lines.append([x0, y0, x1, y1])
        for x0, y0, x1, y1 in lines:
            draw.rectangle(
                [x0 - padding, y0 - padding, x1 + padding, y1 + padding], fill="black")

    def _match_and_redact_ocr_words(
        self,
        draw: 'ImageDraw.ImageDraw',
        ocr_words: list,
        items: List['RedactionItem'],
        padding: int = 4,
    ) -> int:
        """
        Draw black rectangles over OCR words that match any PII item.

        Shared helper used by both _redact_ocr_page() (full-page OCR) and
        _redact_embedded_images() (per-image OCR).

        Args:
            draw: PIL ImageDraw instance already bound to the target image.
            ocr_words: List of (word_text, (x0, y0, x1, y1)) tuples in pixel space.
            items: RedactionItems to locate and cover.
            padding: Extra pixels of coverage around each matched bbox.

        Returns:
            Number of PII word-groups covered. The texts are added to _found:
            the caller settles them once the picture is on the page.
        """
        redacted_count = 0

        ticked = {word for i in items for word in _plain_words(i.text)}

        # The words as one text, for names whose parts OCR joins or divides
        # differently from the way they were selected.
        joined, owner = "", []   # owner[i]: which word character i belongs to
        for index, (word, _) in enumerate(ocr_words):
            joined += word + " "
            owner += [index] * (len(word) + 1)
        readings = _Readings(joined)

        for item in items:
            pii_text = item.text.strip()
            if len(pii_text) < 2:
                continue
            drawn = set()   # indexes of the words covered for this item
            own, counted = _plain_words(pii_text), False   # see _may_be

            # Two-letter PII keeps its case ("Do" the surname, not "do"), so
            # the OCR word is compared as written too — see _is_case_sensitive_pii.
            exact_case = _is_case_sensitive_pii(pii_text)
            pii_lower = _fold_text(pii_text if exact_case else pii_text.lower())
            pii_words = pii_lower.split()

            if len(pii_words) == 1:
                # Single-word PII: match individual OCR words
                for index, (ocr_word, pixel_bbox) in enumerate(ocr_words):
                    # A lowercase "young" is the word, not the surname Young
                    # (case_rules). Checked before every branch below, the
                    # fuzzy one included: "young" is one letter from "Young"
                    # once lowercased, and would otherwise match anyway.
                    if not case_allows(pii_text, _fold_text(ocr_word)):
                        continue
                    ocr_lower = _fold_text(ocr_word if exact_case else ocr_word.lower())
                    # Preserve curly apostrophes in cleaned form
                    ocr_clean = re.sub(r"[^\w'\u2019]", '', ocr_lower)
                    if (
                        ocr_clean == pii_lower
                        or ocr_clean == pii_lower + "'s"
                        or ocr_clean == pii_lower + "\u2019s"
                        or ocr_clean.rstrip(".,;:!?") == pii_lower
                        # Exact match for PII with special chars (emails, URLs)
                        # A number is found below, in any spacing and whole.
                        or (not pii_lower.isalpha() and pii_lower in ocr_lower
                            and not number_core(pii_text))
                        or self._fuzzy_word_match(ocr_clean, pii_lower)
                    ):
                        x0, y0, x1, y1 = pixel_bbox
                        draw.rectangle(
                            [x0 - padding, y0 - padding, x1 + padding, y1 + padding],
                            fill="black",
                        )
                        redacted_count += 1
                        drawn.add(index)
                        counted |= _may_be(own, _plain_words(ocr_word), ticked)
            else:
                # Multi-word PII (e.g. "Joe Bloggs"): find consecutive OCR words
                for start_idx in range(len(ocr_words) - len(pii_words) + 1):
                    match = True
                    for wi, pii_w in enumerate(pii_words):
                        ocr_w = ocr_words[start_idx + wi][0]
                        ocr_clean = re.sub(r"[^\w']", '', _fold_text(ocr_w.lower()))
                        if (
                            ocr_clean != pii_w
                            and ocr_clean.rstrip(".,;:!?") != pii_w
                            and not self._fuzzy_word_match(ocr_clean, pii_w)
                        ):
                            match = False
                            break
                    if match:
                        indexes = range(start_idx, start_idx + len(pii_words))
                        self._cover_words(draw, [ocr_words[i][1] for i in indexes], padding)
                        redacted_count += 1
                        drawn.update(indexes)
                        counted |= _may_be(own, _plain_words(
                            " ".join(ocr_words[i][0] for i in indexes)), ticked)

            # Whatever else the verifiers read as this text: "Smith-Jones" for
            # "Smith Jones", "Jones" inside it, a name cut at a line end.
            for start, end in _name_spans(pii_text, readings):
                words = set(owner[start:end])
                counted = True
                if not words <= drawn:
                    self._cover_words(
                        draw, [ocr_words[i][1] for i in sorted(words)], padding)
                    redacted_count += 1
                    drawn |= words

            if counted:
                self._found.append(pii_text)

        return redacted_count

    def _redact_embedded_images(self, page: fitz.Page, items: list, ocr_cache: dict = None,
                                ahead: Optional[_ReadAhead] = None) -> int:
        """
        Scan each embedded image on a page with OCR and black out any PII found.

        Used for hybrid pages (text layer + embedded images) where text-layer
        redaction misses PII baked into the image pixels.

        Returns the total number of words redacted across all images on the page.
        """
        images = page.get_images(full=True)
        if not images:
            return 0
        if not self._check_tesseract():
            return 0

        self._resolve_tesseract()

        doc = page.parent
        total_redacted = 0

        for img_info in images:
            xref = img_info[0]
            try:
                img_dict = doc.extract_image(xref)
            except Exception:
                continue
            if not img_dict or not img_dict.get('image'):
                continue

            img_bytes = img_dict['image']
            try:
                pil_img = Image.open(io.BytesIO(img_bytes)).convert("RGB")
            except Exception:
                continue

            # The same logo/letterhead xref often repeats on every page — OCR
            # it once per document rather than once per placement.
            if ocr_cache is not None and xref in ocr_cache:
                ocr_words = ocr_cache[xref]
            else:
                ocr_words = (ahead.words(xref, pil_img) if ahead is not None
                             else _ocr_words(pil_img))
                if ocr_cache is not None:
                    ocr_cache[xref] = ocr_words

            if not ocr_words:
                continue

            draw = ImageDraw.Draw(pil_img)
            redacted_count = self._match_and_redact_ocr_words(draw, ocr_words, items)
            if redacted_count == 0:
                continue

            out_buf = io.BytesIO()
            pil_img.save(out_buf, format="PNG")
            out_buf.seek(0)
            try:
                page.replace_image(xref, stream=out_buf.read())
            except Exception:
                self._settle(page, False)
                continue
            self._settle(page, True)
            total_redacted += redacted_count

        return total_redacted

    def _boxes_across_pictures(self, page: fitz.Page,
                               items: List['RedactionItem']) -> Tuple[List[fitz.Rect], List[str]]:
        """
        The boxes, and the texts they are for, where a selected text can be read in pictures that touch: a name cut
        across two strips of a scan is in neither of them. The boxes are for
        the page, and take the pixels under them out of every strip.
        """
        areas = touching_pictures(page)
        if not areas or not self._check_tesseract():
            return [], []
        self._resolve_tesseract()

        class Boxes(list):
            def rectangle(self, box, fill=None):
                self.append(box)

        boxes = Boxes()
        whole = render_page(page, RENDER_DPI)
        scale = 72 / RENDER_DPI
        for area in areas:
            corner = [round(v / scale) for v in area.tl]
            picture = whole.crop((*corner, *(round(v / scale) for v in area.br)))
            words = [(word, (x0 + corner[0], y0 + corner[1], x1 + corner[0], y1 + corner[1]))
                     for word, (x0, y0, x1, y1) in _ocr_words(picture)]
            self._match_and_redact_ocr_words(boxes, words, items)
        texts, self._found = self._found, []
        return [fitz.Rect(box) * fitz.Matrix(scale, scale) * page.derotation_matrix
                for box in boxes], texts

    # ── Signature detection ────────────────────────────────────────────

    # Thresholds for the heuristic — tuned against real AU psych reports.
    SIGNATURE_MIN_ASPECT = 2.0       # Signatures are wide, not square/tall
    SIGNATURE_MAX_RECT_WIDTH = 250   # Points on page — excludes full-width banners
    SIGNATURE_MIN_PX_WIDTH = 50      # Pixel width — excludes tiny icons
    SIGNATURE_MAX_PX_HEIGHT = 200    # Pixel height — excludes photos/scans
    SIGNATURE_MAX_INK_RATIO = 0.30   # Ink coverage — signatures are sparse strokes

    def _redact_signature_images(self, page: fitz.Page) -> int:
        """
        Detect and black out likely handwritten signature images on a page.

        Iterates all embedded images and applies a heuristic to identify
        signatures: wide aspect ratio, small physical size, sparse ink.
        Matching images are replaced with a solid black rectangle.

        Returns the number of signature images redacted.
        """
        images = page.get_images(full=True)
        if not images:
            return 0

        doc = page.parent
        count = 0

        for img_info in images:
            xref = img_info[0]
            try:
                img_dict = doc.extract_image(xref)
            except Exception:
                continue
            if not img_dict or not img_dict.get('image'):
                continue

            # Get image rect on the page for physical-size check
            rects = page.get_image_rects(xref)
            if not rects:
                continue
            rect = rects[0]  # Use the first placement

            img_bytes = img_dict['image']
            try:
                pil_img = Image.open(io.BytesIO(img_bytes))
            except Exception:
                continue

            if self._is_likely_signature(pil_img, rect):
                # Replace the image with a solid black rectangle
                black_img = Image.new("RGB", pil_img.size, (0, 0, 0))
                out_buf = io.BytesIO()
                black_img.save(out_buf, format="PNG")
                out_buf.seek(0)
                try:
                    page.replace_image(xref, stream=out_buf.read())
                    count += 1
                except Exception:
                    continue

        return count

    def _is_likely_signature(self, img: Image.Image, rect: fitz.Rect) -> bool:
        """
        Heuristic check for whether an embedded image is a handwritten signature.

        Criteria (all must pass):
        1. Wide aspect ratio (> 2:1) — signatures are horizontal strokes
        2. Small physical size on page (< 250pt wide) — not a letterhead/banner
        3. Reasonable pixel dimensions (width > 50, height < 200) — not icons/photos
        4. Low ink ratio (< 30%) — sparse strokes on a mostly-blank background

        Args:
            img: PIL Image of the embedded image.
            rect: The image's placement rectangle on the PDF page (points).

        Returns:
            True if the image likely contains a handwritten signature.
        """
        w, h = img.size
        if h == 0:
            return False

        # 1. Aspect ratio
        aspect = w / h
        if aspect < self.SIGNATURE_MIN_ASPECT:
            return False

        # 2. Physical size on page
        if rect.width > self.SIGNATURE_MAX_RECT_WIDTH:
            return False

        # 3. Pixel dimensions
        if w < self.SIGNATURE_MIN_PX_WIDTH or h > self.SIGNATURE_MAX_PX_HEIGHT:
            return False

        # 4. Ink ratio — proportion of dark pixels
        gray = np.array(img.convert("L"))
        ink_ratio = (gray < 128).sum() / gray.size
        if ink_ratio > self.SIGNATURE_MAX_INK_RATIO:
            return False

        return True

    def _redact_ocr_page(self, page: fitz.Page, items: List['RedactionItem'],
                         ahead: Optional[_ReadAhead] = None) -> int:
        """
        Redact PII on an image-only page using OCR to locate words.

        Renders the page at 300 DPI, OCRs to get word bounding boxes,
        draws opaque black rectangles over matching regions on the PIL
        image, then replaces the page content with the modified image.

        Cannot use add_redact_annot + apply_redactions here because
        PDF_REDACT_IMAGE_REMOVE would destroy the entire full-page scan
        image (the whole page IS one image on scanned PDFs).

        Args:
            page: PyMuPDF page object (image-only — no text layer).
            items: RedactionItems to locate and cover.
            ahead: OCR already under way for this document's scanned pages.

        Returns:
            Number of PII word-groups successfully redacted via OCR.
        """
        if not self._check_tesseract():
            # This page is image-only and its PII can only be located via OCR.
            # If the OCR engine is missing we cannot redact it — fail loudly
            # rather than emit a document with unredacted PII.
            raise RuntimeError(
                f"OCR engine (Tesseract) unavailable — cannot redact "
                f"image-only page {page.number + 1}"
            )

        self._resolve_tesseract()

        # Render page at 300 DPI for high-quality OCR
        img = render_page(page, RENDER_DPI)

        # OCR with word-level bounding boxes
        ocr_words = (ahead.words(page.number + 1, img) if ahead is not None
                     else _ocr_words(img))

        if not ocr_words:
            return 0

        # Draw black rectangles over matching PII words via the shared helper
        draw = ImageDraw.Draw(img)
        redacted_count = self._match_and_redact_ocr_words(draw, ocr_words, items)

        if redacted_count == 0:
            return 0

        # Replace the page content with the redacted image.
        # Convert PIL image back to PNG bytes.
        img_bytes = io.BytesIO()
        img.save(img_bytes, format="PNG")
        img_bytes.seek(0)

        # Clear the page and insert the modified image at the same dimensions.
        self._replace_page_with_image(page, img_bytes.read())
        self._settle(page, True)

        return redacted_count

    def _delete_pii_widgets(self, page: fitz.Page, redacted_texts: list,
                            form: Dict[int, form_fields.Field]):
        """
        Delete form widgets that hold any of the redacted texts.

        PDF form fields (AcroForm widgets) store values in annotation
        dictionaries, which apply_redactions() does not touch. The only
        reliable way to remove the data is to delete the widget entirely.

        Widgets are told apart by xref, never by field name: a merged form can
        use one name twice, and going by name deleted the wrong one.

        Raises if a widget cannot be deleted, which fails the document.
        """
        xrefs = [a[0] for a in page.annot_xrefs() if a[1] == fitz.PDF_ANNOT_WIDGET]
        if not xrefs or not redacted_texts:
            return
        # A box with no stored appearance is drawn from its value as the page
        # is read. The page's own text is redacted by now, so a hit here is a
        # widget's.
        page_text = page.get_text()
        shown = _visible_names(redacted_texts, page_text)

        for xref in xrefs:
            strings = [s for owner in (xref, *form[xref].parents)
                       for s in form[owner].values]
            holds = _field_holds(redacted_texts, strings)
            if not holds and shown:
                box_text = page.get_text(clip=page.load_widget(xref).rect)
                holds = any(_pii_visible_in_text(t, box_text) for t in shown)
            if holds:
                self._delete_widget(page, xref)

    @staticmethod
    def _delete_widget(page: fitz.Page, xref: int):
        """Delete one widget, or raise. The message never says what it held."""
        def present():
            return xref in [a[0] for a in page.annot_xrefs()]

        try:
            # Not page.delete_widget first: it also builds the NEXT widget,
            # which holds a second handle on the source PDF that doc.close()
            # does not release. On Windows that left the teacher's original
            # locked after the run.
            page.delete_annot(page.load_widget(xref)._annot)
        except Exception:
            if present():
                try:
                    page.delete_widget(page.load_widget(xref))
                except Exception:
                    pass   # judged by the check below
        if present():
            raise RuntimeError(
                f"a form field on page {page.number + 1} holds a selected item "
                "and could not be removed"
            )

    @staticmethod
    def _clear_pii_fields(doc: fitz.Document, redacted_texts: list,
                          form: Dict[int, form_fields.Field]):
        """
        Blank what is left of the form that must not be passed on.

        A deleted widget can inherit its value from a parent field, and a form
        can list a field that is on no page; neither goes with a widget. A
        field's own name and tooltip are blanked without deleting the field.
        An appearance nobody can read, or that the page never shows, goes too:
        no check could vouch for it.
        """
        # XFA is a second copy of the form, answers included, and a script can
        # hold anything. Like /Names, a redacted copy has no use for either.
        form_fields.strip_xfa(doc)
        for xref, field in form.items():
            if field.has_action:
                form_fields.clear_actions(doc, xref)
            if not redacted_texts:
                continue
            if _field_holds(redacted_texts, field.values):
                form_fields.clear_values(doc, xref)
            if _field_holds(redacted_texts, field.labels):
                form_fields.clear_labels(doc, xref)
            if field.drop_appearance:
                form_fields.clear_appearance(doc, xref)

    def _delete_pii_links(self, page: fitz.Page, redacted_texts: list):
        """Remove links that go to an address, file or place holding PII."""
        for link in page.get_links():
            if any(_kept_beside_the_page(t, target)
                   for target in _link_targets(link) for t in redacted_texts):
                page.delete_link(link)

    def _delete_pii_annotations(self, page: fitz.Page, redacted_texts: list):
        """Remove non-widget annotations whose text fields contain PII."""
        annots = list(page.annots()) if page.annots() else []
        for annot in annots:
            if annot.type[0] == fitz.PDF_ANNOT_WIDGET:
                continue
            if annot.type[0] in _EMBEDDING_ANNOT_TYPES:
                page.delete_annot(annot)
                continue
            if any(_kept_beside_the_page(pii_text, field_text)
                   for field_text in note_texts(annot) for pii_text in redacted_texts):
                page.delete_annot(annot)

    def _redact_bookmarks(self, doc: fitz.Document, redacted_texts: list):
        """Replace PII in bookmark/outline titles with [REDACTED]."""
        toc = doc.get_toc(simple=False)
        if not toc:
            return
        for entry in toc:
            if any(_kept_beside_the_page(t, target)
                   for target in _link_targets(entry[3]) for t in redacted_texts):
                for key in ("A", "Dest"):
                    doc.xref_set_key(entry[3]["xref"], key, "null")
                # For set_toc below, which writes every entry again.
                entry[2], entry[3] = -1, {"kind": fitz.LINK_NONE, "xref": entry[3]["xref"]}
        modified = False
        for entry in toc:
            for pii_text in redacted_texts:
                title = entry[1]
                if not _kept_beside_the_page(pii_text, title):
                    continue
                if len(pii_text.strip()) >= 2:
                    done = len(title)
                    for start, end in sorted(set(_name_spans(pii_text, title, any_case=True)),
                                             reverse=True):
                        if end <= done:
                            title, done = title[:start] + "[REDACTED]" + title[end:], start
                entry[1] = re.sub(re.escape(_fold_text(pii_text)), "[REDACTED]",
                                  _fold_text(title), flags=re.IGNORECASE)
                modified = True
        if modified:
            doc.set_toc(toc)

    def verify_redaction(self, pdf_path: Path, original_text: str) -> Tuple[bool, str]:
        """
        Verify that text has been successfully redacted

        Args:
            pdf_path: Path to redacted PDF
            original_text: Text that should have been redacted

        Returns:
            Tuple of (is_redacted, message)
        """
        try:
            doc = fitz.open(str(pdf_path))
            all_text = ""

            for page in doc:
                all_text += page.get_text()

                # Also check form widget field values — these live outside the
                # content stream and are invisible to get_text().
                try:
                    for w in page.widgets():
                        val = w.field_value
                        if val and isinstance(val, str):
                            all_text += " " + val
                except Exception:
                    pass

            doc.close()

            # Check if the text still appears (whole-word — substring checks
            # false-flagged short names inside longer words, e.g. Ann/Annual)
            if _pii_visible_in_text(original_text, all_text):
                return False, f"Text still found in document: {original_text}"
            else:
                return True, "Text successfully redacted"

        except Exception as e:
            return False, f"Error verifying redaction: {str(e)}"

    def verify_text_layer(self, pdf_path: Path,
                          redacted_texts: List[str]) -> Tuple[bool, List[str]]:
        """
        Read the finished file's own text again, notes, links and bookmarks included,
        and look for every selected text. Same contract as verify_redaction_ocr.

        OCR reads the page as a picture, so it misses a name printed sideways,
        in small pale type or behind something else, which copy and paste
        still gives away.
        """
        failures = []
        doc = None
        try:
            doc = fitz.open(str(pdf_path))
            for page in doc:
                page_text = page.get_text(flags=_TEXT_FLAGS)
                for text in _visible_names(redacted_texts, page_text):
                    failures.append(
                        f"Page {page.number + 1}: '{text}' still in the page's text")
                notes = "\n\n".join(
                    t for a in page.annots() if a.type[0] != fitz.PDF_ANNOT_WIDGET
                    for t in note_texts(a))
                for text in _visible_names(redacted_texts, notes):
                    failures.append(f"Page {page.number + 1}: '{text}' still in a note")
                targets = "\n\n".join(t for link in page.get_links() for t in _link_targets(link))
                for text in _visible_names(redacted_texts, targets):
                    failures.append(f"Page {page.number + 1}: '{text}' still in a link")
            titles = "\n\n".join(
                t for entry in doc.get_toc(simple=False) for t in (entry[1], *_link_targets(entry[3])))
            for text in _visible_names(redacted_texts, titles):
                failures.append(f"'{text}' still in a bookmark")
        except Exception as e:
            failures.append(f"Text-layer verification error: {str(e)}")
        finally:
            if doc is not None:
                doc.close()   # before the caller renames the file (rule 67)
        return (len(failures) == 0, failures)

    def _strip_metadata(self, doc: fitz.Document):
        """Strip all identifying metadata from the PDF"""
        # set_metadata({}) nulls the whole /Info dictionary, so custom keys
        # (e.g. /StudentName) go too, not just the standard eight.
        doc.set_metadata({})

        # Remove XMP metadata
        doc.del_xml_metadata()

        # Remove embedded files (the name tree here; page-level file
        # attachments and media annotations are removed in _delete_pii_annotations)
        if hasattr(doc, 'embfile_count') and doc.embfile_count() > 0:
            for name in list(doc.embfile_names()):
                doc.embfile_del(name)

        # Note: Form XObjects (PDF subtype /Form) may contain images with PII.
        # PyMuPDF does not expose a reliable API for enumerating Form XObject
        # image resources (page.get_xobjects() does not exist). The existing
        # _redact_embedded_images() covers most embedded images but may miss
        # images nested inside Form XObjects. This is a known limitation.

        # Note: Optional Content Groups (OCGs/layers) may hide text.
        # PyMuPDF's page.get_text() already reads ALL layers (visible and hidden),
        # so text-layer detection works. However, annotation content on hidden
        # layers may be missed. This is a very low-probability scenario.

        # Strip tagged PDF structure (ActualText/Alt attributes contain original text)
        try:
            cat_xref = doc.pdf_catalog()
            doc.xref_set_key(cat_xref, "MarkInfo", "null")
            doc.xref_set_key(cat_xref, "StructTreeRoot", "null")
        except Exception:
            pass  # Some PDFs may not have a catalog

        # Strip Names dictionary (contains JavaScript, named destinations)
        # Safe for redacted copies — the output doesn't need JS or named dests
        try:
            cat_xref = doc.pdf_catalog()
            names_type, _ = doc.xref_get_key(cat_xref, "Names")
            if names_type != "null":
                doc.xref_set_key(cat_xref, "Names", "null")
        except Exception:
            pass

        self._strip_hidden_carriers(doc)

    @staticmethod
    def _keep_plain_action(doc: fitz.Document, xref: int, may_act: bool = True) -> None:
        """
        Leave a link or bookmark going to a web address or a place in this
        document, whose targets are checked. Scripts, other files on the
        computer, and whatever runs on hover or afterwards can hold anything.
        """
        # SE and SD lead to the hidden description of the text, words and all.
        def clear(xref, *keys):
            for key in keys:
                if doc.xref_get_key(xref, key)[0] != "null":
                    doc.xref_set_key(xref, key, "null")

        clear(xref, "AA", "PA", "SE")
        kind, action = doc.xref_get_key(xref, "A")
        if not may_act or doc.xref_get_key(xref, "A/S")[1] not in ("/URI", "/GoTo"):
            clear(xref, "A")
        elif kind == "xref":   # xref_set_key writes nonsense past a reference
            clear(int(action.split()[0]), "Next", "SD")
        else:
            clear(xref, "A/Next", "A/SD")

    def _strip_hidden_carriers(self, doc: fitz.Document) -> None:
        """Null page thumbnails, page/image XMP and PieceInfo, the catalog's PieceInfo,
        scripts, page labels, and the names of layers and notes.

        None of these are drawn on the page, so a render never shows a name
        held in them, but each can carry the original text or a copy of the page.
        """
        for page in doc:
            for key in ("Thumb", "Metadata", "PieceInfo", "AA"):
                try:
                    if doc.xref_get_key(page.xref, key)[0] != "null":
                        doc.xref_set_key(page.xref, key, "null")
                except Exception:
                    pass
            for xref, kind, *_ in page.annot_xrefs():
                # RC is a second copy of a note's words, NM a name for it that
                # nobody sees. What a link says about itself is not shown either.
                if kind != fitz.PDF_ANNOT_WIDGET:   # _clear_pii_fields does those
                    self._keep_plain_action(doc, xref, may_act=kind == fitz.PDF_ANNOT_LINK)
                for key in ("RC", "NM", *(("Contents", "T", "TU") if kind == fitz.PDF_ANNOT_LINK else ())):
                    if doc.xref_get_key(xref, key)[0] != "null":
                        doc.xref_set_key(xref, key, "null")
        for xref in range(1, doc.xref_length()):
            try:
                if (
                    doc.xref_get_key(xref, "Subtype")[1] == "/Image"
                    and doc.xref_get_key(xref, "Metadata")[0] != "null"
                ):
                    doc.xref_set_key(xref, "Metadata", "null")
            except Exception:
                pass
        for xref in doc.get_outline_xrefs():
            self._keep_plain_action(doc, xref)
        for key in ("PieceInfo", "OpenAction", "AA", "PageLabels", "Dests", "URI", "Collection"):
            try:
                doc.xref_set_key(doc.pdf_catalog(), key, "null")
            except Exception:
                pass
        # Each its own name: saving merges objects that are alike, and a layer
        # that is off with one that is on.
        for number, xref in enumerate(doc.get_ocgs(), 1):
            doc.xref_set_key(xref, "Name", f"(Layer {number})")
        # The list of layers can hold headings of its own, so it becomes a plain
        # one. Through MuPDF: xref_set_key writes nonsense past a reference.
        m = fitz.mupdf
        pdf = m.pdf_document_from_fz_document(doc.this)
        layers = m.pdf_dict_gets(m.pdf_dict_gets(m.pdf_trailer(pdf), "Root"), "OCProperties")
        if m.pdf_is_dict(layers):
            m.pdf_dict_dels(layers, "Configs")
            shown = m.pdf_dict_gets(layers, "D")
            if m.pdf_is_dict(shown):
                for key in ("Name", "Creator"):
                    m.pdf_dict_dels(shown, key)
                order = m.pdf_new_array(pdf, 1)
                for xref in doc.get_ocgs():
                    m.pdf_array_push(order, m.pdf_new_indirect(pdf, xref, 0))
                m.pdf_dict_puts(shown, "Order", order)

    def verify_redaction_ocr(self, pdf_path: Path, redacted_texts: List[str],
                             on_page: OnPage = None) -> Tuple[bool, List[str]]:
        """
        Verify redaction by rendering pages as images, OCR-ing them,
        and checking that no redacted strings remain visible.

        Args:
            pdf_path: Path to the redacted PDF
            redacted_texts: List of text strings that should have been redacted
            on_page: Called with (page number from 1, page count) as each page
                is checked

        Returns:
            Tuple of (all_clean, list_of_failure_messages)
        """
        failures = []

        # The handle is released in `finally`: on Windows an open handle keeps
        # the file locked, and the very next thing the caller does after a
        # verification error is try to rename this file to .UNVERIFIED.pdf.
        doc = None
        try:
            doc = fitz.open(str(pdf_path))

            pages = ((page.number + 1, render_page(page, RENDER_DPI)) for page in doc)
            with closing(ocr_in_order(pages, _ocr_text)) as answers:
                for page_num, answer in answers:
                    _report_page(on_page, page_num, len(doc))
                    ocr_text = answer.result()

                    # Check each redacted string (whole-word — see _pii_visible_in_text)
                    for text in _visible_names(redacted_texts, ocr_text):
                        failures.append(
                            f"Page {page_num}: '{text}' still visible after redaction"
                        )

        except Exception as e:
            failures.append(f"OCR verification error: {str(e)}")
        finally:
            if doc is not None:
                doc.close()

        return (len(failures) == 0, failures)

    def verify_no_hidden_residue(self, pdf_path: Path, redacted_texts: List[str],
                                 on_page: OnPage = None) -> Tuple[bool, List[str]]:
        """
        Check the layers a page render cannot show.

        verify_redaction_ocr reads the rendered page, so an image whose name
        pixels sit under a black vector box, a file attachment, the document
        properties and a page thumbnail all pass it. This reads each of them
        directly. Same contract as verify_redaction_ocr: (all_clean, failures),
        and the handle is released in `finally`.

        Image text goes through _pii_visible_in_text, so the case rules
        (rules 7, 7a) apply here exactly as they do to the rendered page:
        a disagreement would quarantine correct output.
        """
        failures = []
        doc = None
        try:
            doc = fitz.open(str(pdf_path))
            failures.extend(self._image_residue(doc, redacted_texts))
            failures.extend(self._field_residue(pdf_path, redacted_texts))
            failures.extend(self._info_residue(doc))
            if doc.embfile_count() > 0:
                failures.append(
                    f"{doc.embfile_count()} embedded file(s) still attached"
                )
            for page in doc:
                _report_page(on_page, page.number + 1, len(doc))
                if any(a.type[0] in _EMBEDDING_ANNOT_TYPES for a in page.annots()):
                    failures.append(
                        f"Page {page.number + 1}: file attachment or media annotation still present"
                    )
                if doc.xref_get_key(page.xref, "Thumb")[0] != "null":
                    failures.append(f"Page {page.number + 1}: page thumbnail still present")
        except Exception as e:
            failures.append(f"Hidden-residue verification error: {str(e)}")
        finally:
            if doc is not None:
                doc.close()

        return (len(failures) == 0, failures)

    def _image_residue(self, doc: fitz.Document, redacted_texts: List[str]) -> List[str]:
        """OCR every stored image's own pixels, not the page they are drawn on.

        The one exception is an image the page render already shows in full
        (_images_the_render_shows): verify_redaction_ocr OCRs that render at
        300 DPI, so reading the same pixels again only costs time.
        """
        failures = []
        try:
            skip = self._images_the_render_shows(doc)
            images = ((xref, self._image_for_ocr(doc, xref))
                      for xref in range(1, doc.xref_length())
                      if doc.xref_get_key(xref, "Subtype")[1] == "/Image"
                      and xref not in skip)
            with closing(ocr_in_order(images, _ocr_text)) as answers:
                for xref, answer in answers:
                    ocr_text = answer.result()
                    for text in _visible_names(redacted_texts, ocr_text):
                        failures.append(
                            f"Stored image {xref}: '{text}' still readable in the image data"
                        )
        except Exception as e:
            # Fail closed: an image nobody could read may still hold the name.
            failures.append(f"Stored-image check could not run: {str(e)}")
        return failures

    @staticmethod
    def _field_residue(pdf_path: Path, redacted_texts: List[str]) -> List[str]:
        """Selected texts left in a form field, hidden ones included, and
        anything _clear_pii_fields should have taken out. Same rule and same
        strings as the removal (_field_holds, read_form). Names the kind of
        field, never what it holds."""
        failures = []
        with fitz.open(str(pdf_path)) as doc:   # read_form needs its own handle
            if form_fields.has_xfa(doc):
                failures.append("Form data (XFA) still present")
            if form_fields.has_inline_fields(doc):
                failures.append("Form fields stored in a way that cannot be checked")
            for field in form_fields.read_form(doc).values():
                where = f"Form field ({field.kind}): "
                if _field_holds(redacted_texts, field.values + field.labels):
                    failures.append(where + "a selected item is still stored in it")
                if field.drop_appearance:
                    failures.append(where + "its stored picture cannot be checked")
                if field.has_action:
                    failures.append(where + "a script or action is still attached")
        return failures

    @classmethod
    def _images_the_render_shows(cls, doc: fitz.Document) -> set:
        """Images whose every pixel the 300 DPI page render shows, unhidden.

        That is a scanned page, and every page _replace_page_with_image
        rebuilt: see _sole_unhidden_image. Every other image is read, and so
        is one of these if any other page uses it as well.

        Fails closed: an error while deciding means the image is read. This
        can only ever skip work the render check has already done.
        """
        candidates, must_read = set(), set()
        for page in doc:
            try:
                images = {img[0] for img in page.get_images(full=True)}
            except Exception:
                return set()   # no telling which images this page uses
            try:
                xref = cls._sole_unhidden_image(page)
            except Exception:
                xref = None
            if xref is not None:
                candidates.add(xref)
            else:
                must_read.update(images)
        return candidates - must_read

    @classmethod
    def _render_shows_the_page_image(cls, page: fitz.Page) -> bool:
        try:
            return cls._sole_unhidden_image(page) is not None
        except Exception:
            return False

    @staticmethod
    def _sole_unhidden_image(page: fitz.Page) -> Optional[int]:
        """
        The page's one image, if the page draws that image in full and does
        nothing else; otherwise None.

        On a text-layer page the image can sit under a black box (the hidden
        residue the caller exists for). A second image, a shading or an
        annotation can cover it; a clip, a mask or transparency can hide part
        of it; a small, off-page, turned or squashed placement shows less than
        the stored pixels hold; and so does a picture finer than the render.
        """
        images = page.get_images(full=True)
        if len({img[0] for img in images}) != 1:
            return None
        xref, smask = images[0][0], images[0][1]
        doc = page.parent
        # A mask hides pixels, and a Decode array can turn them all white.
        if smask or any(doc.xref_get_key(xref, key)[0] != "null"
                        for key in ("SMask", "Mask", "Decode")):
            return None

        # The page's own instructions may only place an image. This is what
        # catches a clip made of blank text, which none of the calls below
        # report, and transparency.
        words = page.read_contents().split()
        operators = [w for w in words
                     if not w.startswith(b"/") and not _PDF_NUMBER.fullmatch(w)]
        if not set(operators) <= {b"q", b"Q", b"cm", b"Do"} or operators.count(b"Do") != 1:
            return None

        # What is actually drawn, annotations and nested forms included.
        # extended=True because a plain get_drawings() leaves out clips.
        if [entry[0] for entry in page.get_bboxlog()] != ["fill-image"]:
            return None
        if page.get_text("words") or page.get_drawings(extended=True):
            return None

        placed = page.get_image_rects(xref, transform=True)
        if len(placed) != 1:
            return None
        r, matrix = placed[0]
        box = page.cropbox
        inside = (r.x0 >= box.x0 - 1 and r.y0 >= box.y0 - 1
                  and r.x1 <= box.x1 + 1 and r.y1 <= box.y1 + 1)
        page_sized = r.width >= 0.9 * box.width and r.height >= 0.9 * box.height
        if not (inside and page_sized):
            return None

        # Shown as it is stored: not turned (by the page's /Rotate either),
        # mirrored, tilted or squashed. The render's OCR can miss a name in a
        # picture that is, though the picture's own pixels hold it plainly.
        shown = matrix * page.rotation_matrix
        if shown.a <= 0 or shown.d <= 0 or abs(shown.b) > 0.5 or abs(shown.c) > 0.5:
            return None
        width, height = images[0][2], images[0][3]
        across, down = shown.a / width, shown.d / height
        if abs(across - down) > 0.01 * max(across, down):
            return None

        # Not squeezed: a sharp picture on a small page, or a 600 DPI scan,
        # loses small print in the 300 DPI render that its own pixels keep.
        finest = RENDER_DPI / 72 * RENDER_SLACK   # stored pixels per point
        return xref if max(1 / across, 1 / down) <= finest else None

    @staticmethod
    def _image_for_ocr(doc: fitz.Document, xref: int) -> Image.Image:
        """The image's stored pixels; MuPDF decodes any format Pillow cannot."""
        try:
            img = Image.open(io.BytesIO(doc.extract_image(xref)["image"]))
            img.load()
            return img
        except Exception:
            pix = fitz.Pixmap(doc, xref)
            if pix.alpha or (pix.colorspace and pix.colorspace.n not in (1, 3)):
                pix = fitz.Pixmap(fitz.csRGB, pix, 0)
            return Image.open(io.BytesIO(pix.tobytes("png")))

    @staticmethod
    def _info_residue(doc: fitz.Document) -> List[str]:
        """Any /Info key with a value, except MuPDF's own Producer stamp.

        Checks the trailer's /Info and an /Info inside the catalog: MuPDF
        1.27.2 writes the second, not the first (CLAUDE.md rule 10). Readers
        ignore a catalog /Info, but it still carries whatever is in it.
        """
        failures = []
        for owner, where in ((-1, ""), (doc.pdf_catalog(), " (catalog /Info)")):
            kind, value = doc.xref_get_key(owner, "Info")
            if kind == "null":
                continue
            if kind == "xref":
                keys = doc.xref_get_keys(int(value.split()[0]))
            elif kind == "dict":
                # No API lists an inline dictionary's keys. Every name in its
                # text is a candidate; a name that is not a key reads as null.
                keys = sorted(set(re.findall(r"/([^\s/<>\[\]()]+)", value)))
            else:
                failures.append(f"Document properties{where} still present")
                continue
            set_keys = []
            for key in keys:
                vkind, v = doc.xref_get_key(owner, f"Info/{key}")
                if vkind == "null" or not v.strip() or v.strip() in ("()", "<>"):
                    continue
                if key == "Producer" and v.startswith("MuPDF"):
                    continue
                set_keys.append(key)
            if set_keys:
                failures.append(f"Document properties{where} still set: {', '.join(set_keys)}")
        return failures

    def create_redacted_copy(self, input_pdf: Path, output_folder: Path, redactions: List[RedactionItem]) -> Tuple[bool, str, Path]:
        """
        Create a redacted copy with _redacted suffix

        Args:
            input_pdf: Source PDF
            output_folder: Folder to save redacted copy
            redactions: List of redaction items

        Returns:
            Tuple of (success, message, output_path)
        """
        # Create output filename
        output_filename = f"{input_pdf.stem}_redacted.pdf"
        output_path = output_folder / output_filename

        # Perform redaction
        success, message = self.redact_pdf(input_pdf, output_path, redactions)

        if success:
            return True, message, output_path
        else:
            return False, message, None

    def count_redactions_by_category(self, redactions: List[RedactionItem]) -> Dict[str, int]:
        """
        Count redactions by category

        Args:
            redactions: List of redaction items (must have 'category' attribute)

        Returns:
            Dictionary of category counts
        """
        counts = {}
        for item in redactions:
            category = getattr(item, 'category', 'Unknown')
            counts[category] = counts.get(category, 0) + 1
        return counts
