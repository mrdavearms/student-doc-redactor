"""
One number, however it is spaced.

"123456789", "123 456 789" and "123-456-789" are the same student number to a
reader, so once one of them is selected every stage has to find them all:
removal, replacement, file names and every check. They all ask this module. One
that did not would leave the number readable, or quarantine a correct file.
"""

import re
import unicodedata
from functools import lru_cache
from typing import Optional

# What may stand between two characters of a number.
_SEP = "[\\s\\-\u2010-\u2015.()\u200b]"
_NUMBER = re.compile(r"[A-Za-z]{0,3}\d+[A-Za-z]?")
# "12-03-2015", "2015.03.12": a date is matched as it is written.
_DATE = re.compile(r"\d{1,2}[\s\-.]+\d{1,2}[\s\-.]+(?:\d{2}|\d{4})|\d{4}[\s\-.]+\d{1,2}[\s\-.]+\d{1,2}")


@lru_cache(maxsize=4096)
def number_core(text: str) -> Optional[str]:
    """
    The letters and digits of a phone, student, Medicare or other reference
    number, in capitals, or None when the text is something else. Six digits or
    more, or two or three letters and at least four.
    """
    text = re.sub("[\u2010-\u2015]", "-", unicodedata.normalize('NFKC', text or '')).strip()
    if not re.search(r"\d", text) or _DATE.fullmatch(text):
        return None
    core = re.sub(_SEP + r"|^\+", "", text)
    if not core.isascii() or not _NUMBER.fullmatch(core):
        return None
    digits = sum(c.isdigit() for c in core)
    letters = len(core) - len(core.lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"))
    return core.upper() if digits >= 6 or digits >= 4 and letters >= 2 else None


def number_pattern(text: str) -> Optional[str]:
    """
    A regular expression for the number in any spacing, for use with
    IGNORECASE, or None when the text is not one. It does not match inside a
    longer number: not next to a letter or digit, nor to more digits after a
    hyphen or a full stop.
    """
    core = number_core(text)
    if core is None:
        return None
    return (r"(?:\+|\((?=\d+\)))?(?<![A-Za-z0-9])(?<!\d[\-\u2010-\u2015.])"
            + (_SEP + "{0,3}").join(core)
            + r"(?![A-Za-z0-9])(?![\-\u2010-\u2015.]\d)")


def holds_number(text: str, haystack: str) -> bool:
    pattern = number_pattern(text)
    return bool(pattern and re.search(pattern, haystack, re.IGNORECASE))
