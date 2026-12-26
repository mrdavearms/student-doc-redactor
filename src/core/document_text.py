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
_UNSEEN = ("\u034f\u061c\u180e\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u206f"
           "\ufe00-\ufe0f\ufeff")
_INVISIBLE = re.compile(f"[{_UNSEEN}]")
_LETTER = "[^\\W\\d_]"
_APOSTROPHES = "\u02bc\u02bb\u00b4\u2032`\uff07"
# Where a word was split over two lines, the line break goes with the hyphen,
# whatever unseen characters stand around either. U+2028 is the app's own mark
# between table cells, so it stays. "*+" never retries: a long run of these
# characters could otherwise be tried in every possible way.
_HYPHEN = (f"\u00ad(?:(?:[^\\S\u2028]|[\u00ad{_UNSEEN}])*+(?={_LETTER}|['\u2018\u2019{_APOSTROPHES}])"
           f"|[\u00ad{_UNSEEN}]*+)")
_SOFT_HYPHEN = re.compile(_HYPHEN)
# Another apostrophe between two letters, however many unseen characters are
# between it and them.
_LETTER_APOSTROPHE = re.compile(
    f"(?:{_LETTER}|[\u0300-\u036f])(?:{_HYPHEN}|[{_UNSEEN}])*+([{_APOSTROPHES}])"
    f"(?=(?:{_HYPHEN}|[{_UNSEEN}])*+{_LETTER})")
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
    # One character for one, so every place below is a place in the original.
    text = _LETTER_APOSTROPHE.sub(lambda m: m.group()[:-1] + "'", text)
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
                while following < end and (
                        text[following] == '\u00ad' or _INVISIBLE.match(text[following])):
                    following += 1
                if following == end or not _is_mark(text[following]):
                    break
                stop = following + 1
            piece = _normalise_text(
                _INVISIBLE.sub('', text[start:stop]).replace('\u00ad', ''))
            if _stands_apart(c):
                piece = GAP + piece + GAP
        out.append(piece)
        places += [(start, stop)] * len(piece)
        start = stop
    return ''.join(out), places


def normalise(text: str) -> str:
    """The text as detection reads it, with GAP where the page had more."""
    return normalise_mapped(text)[0]


_HYPHEN_AT_LINE_END = re.compile(f"\u00ad(?:(?:[^\\S\u2028]|[\u00ad{_UNSEEN}])*)")


_HYPHEN_IN_NUMBER = re.compile("(?<=\\d)[\u2010-\u2015\u2212](?=\\d)")
_SOFT_HYPHEN_IN_NUMBER = re.compile("(?<=\\d)\u00ad(?=\\d)")
_GAP_IN_NUMBER = re.compile(f"(?<=[\\d\\s-]){GAP}+(?=\\d)|(?<=\\d){GAP}+(?=[\\s-])")


def for_detection(text: str) -> Tuple[str, ...]:
    """
    The text to look for names in, once for each way to read it: with GAP,
    with GAP except inside a number ("2123<gap>45670" is one, but the "2" of a
    footnote is not part of the number before it), and without. The last is
    always the one without. A soft hyphen at a line end becomes a plain one, so
    every line keeps its number.
    """
    if text.isascii():
        return (text,)
    # "15-04-2012" with a hyphen that never breaks, or a longer dash.
    text = _HYPHEN_IN_NUMBER.sub("-", text)
    # A soft one may be shown as a hyphen, or stand for nothing at all.
    with_gaps, shown = (
        normalise(_HYPHEN_AT_LINE_END.sub(
            lambda m: "-" + "\n" * m.group().count("\n") if "\n" in m.group() else m.group(), t))
        for t in (text, _SOFT_HYPHEN_IN_NUMBER.sub("-", text)))
    plain = with_gaps.replace(GAP, "")
    others = dict.fromkeys([with_gaps, shown, _GAP_IN_NUMBER.sub("", with_gaps)])
    return (*(reading for reading in others if reading != plain), plain)


def is_unseen(char: str) -> bool:
    """Whether this character takes no room: a soft hyphen or one of the above."""
    return char == '\u00ad' or bool(_INVISIBLE.match(char))


def without_unseen(text: str) -> str:
    """The text without soft hyphens or anything else that takes no room."""
    return _INVISIBLE.sub('', _SOFT_HYPHEN.sub('', text))


def name_text(name: str) -> str:
    """A name as it would be typed. A zero-width space may stand for a space."""
    name = _SOFT_HYPHEN.sub('', name or '')
    name = ''.join(c for c in name if c == GAP or not _INVISIBLE.match(c))
    return normalise(name).replace(GAP, ' ')
