"""
The one reading of a document's characters that de-identification works on.

Detection reads every page through _normalise_text (Unicode NFKC and straight
quotes), so "So\\ufb01a" with a joined "fi" is reported as "Sofia". Text that is
replaced into, the selected names and the pseudonym map all go through
normalise() here, which is that same reading less the characters nobody sees.
"""

import re

from pii_detector import _normalise_text

# Takes no room, and a word may be broken there: a reader sees "ZorroQuill",
# detection sees two words. Kept by normalise(); matching allows for both.
ZERO_WIDTH_SPACE = "\u200b"

# Take no room and never end a word: joiners, marks for the direction of
# writing, variation selectors, and the soft hyphen (in _SOFT_HYPHEN).
_INVISIBLE = re.compile(
    "[\u034f\u061c\u180e\u200c-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u206f"
    "\ufe00-\ufe0f\ufeff]")
# Where a word was split over two lines, the line break goes with it.
_SOFT_HYPHEN = re.compile("\u00ad+(?:\\s+(?=[a-z]))?")
_LETTER_APOSTROPHE = re.compile(
    "(?<=[^\\W\\d_])[\u02bc\u02bb\u00b4\u2032`\uff07](?=[^\\W\\d_])")


def normalise(text: str) -> str:
    """The text as detection reads it, without characters that take no room."""
    text = _SOFT_HYPHEN.sub('', _INVISIBLE.sub('', text or ''))
    # Before NFKC, which turns U+00B4 into a space and a loose accent.
    return _normalise_text(_LETTER_APOSTROPHE.sub("'", text))
