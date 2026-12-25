"""
The one reading of a document's characters that de-identification works on.

Detection reads every page through _normalise_text (Unicode NFKC and straight
quotes), so "So\ufb01a" with a joined "fi" is reported as "Sofia". Text that is
replaced into, the selected names and the pseudonym map all go through that same
reading here, with one addition: GAP marks each place where the page has
something a plain reading loses. That is a character nobody sees, a soft hyphen,
or the edge of a sign such as a superscript, which reads "Quill\u00b2" as "Quill2"
and would hide where the name ends. Matching lets a GAP stand inside a word and
takes it as the end of one. It is removed before anything is written.
"""

import re
import unicodedata
from typing import List, Tuple

from pii_detector import _normalise_text

GAP = "\u200b"

# Take no room: joiners, zero-width spaces, marks for the direction of writing,
# variation selectors.
_INVISIBLE = re.compile(
    "[\u034f\u061c\u180e\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u206f"
    "\ufe00-\ufe0f\ufeff]")
# Where a word was split over two lines, the line break goes with the hyphen.
# U+2028 is the app's own mark between table cells, so it stays.
_SOFT_HYPHEN = re.compile("\u00ad+(?:[^\\S\u2028]+(?=[^\\W\\d_]))?")
_LETTER_APOSTROPHE = re.compile(
    "(?<=[^\\W\\d_])[\u02bc\u02bb\u00b4\u2032`\uff07](?=[^\\W\\d_])"
    "|(?<=[\u0300-\u036f])[\u02bc\u02bb\u00b4\u2032`\uff07](?=[^\\W\\d_])")
_JAMO = re.compile("[\u1100-\u11ff]+")


def _stands_apart(c: str) -> bool:
    """A sign that reads as letters or digits, but is not part of the word beside it."""
    kind = unicodedata.decomposition(c).partition('>')[0]
    if not kind.startswith('<'):
        return False
    read_as = unicodedata.normalize('NFKC', c)
    if not (read_as[0].isalnum() or read_as[-1].isalnum()):
        return False
    return (kind in ('<super', '<sub', '<circle', '<square', '<fraction')
            or kind == '<compat' and not unicodedata.category(c).startswith('L'))


def _is_mark(c: str) -> bool:
    """An accent, or anything else that joins the character before it."""
    return c > '\x7f' and not _INVISIBLE.match(c) and bool(
        unicodedata.category(c).startswith('M')
        or unicodedata.combining(unicodedata.normalize('NFKC', c)[0]))


def normalise_mapped(text: str) -> Tuple[str, List[Tuple[int, int]]]:
    """The reading, and for each of its characters where it came from in text."""
    text = text or ''
    if text.isascii():
        return text, [(i, i + 1) for i in range(len(text))]
    # Before NFKC, which turns U+00B4 into a space and a loose accent.
    text = _LETTER_APOSTROPHE.sub("'", text)
    out: List[str] = []
    places: List[Tuple[int, int]] = []
    start, end = 0, len(text)
    while start < end:
        c = text[start]
        if c == '\u00ad':
            stop, piece = _SOFT_HYPHEN.match(text, start).end(), GAP
        elif _INVISIBLE.match(c):
            stop, piece = start + 1, GAP
        else:
            jamo = _JAMO.match(text, start)
            stop = jamo.end() if jamo else start + 1
            while True:
                following = stop
                while following < end and _INVISIBLE.match(text[following]):
                    following += 1
                if following == end or not _is_mark(text[following]):
                    break
                stop = following + 1
            piece = _normalise_text(_INVISIBLE.sub('', text[start:stop]))
            if _stands_apart(c):
                piece = GAP + piece + GAP
        out.append(piece)
        places += [(start, stop)] * len(piece)
        start = stop
    return ''.join(out), places


def normalise(text: str) -> str:
    """The text as detection reads it, with GAP where the page had more."""
    return normalise_mapped(text)[0]


def name_text(name: str) -> str:
    """A name as it would be typed. A zero-width space may stand for a space."""
    name = _SOFT_HYPHEN.sub('', name or '')
    name = ''.join(c for c in name if c == GAP or not _INVISIBLE.match(c))
    return normalise(name).replace(GAP, ' ')
