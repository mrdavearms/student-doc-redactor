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
_SEP = "[\\s\\-\u2010-\u2015\u2212.()_\u200b]"
# The shape of a student number, printed in threes or not: any space on the
# line, or any hyphen or dash, between the groups.
_GROUP_SEP = "(?:[^\\S\\n]|[\\-\u2010-\u2015\u2212])?"
NINE_DIGITS = r"\d{3}" + _GROUP_SEP + r"\d{3}" + _GROUP_SEP + r"\d{3}"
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
    text = re.sub("[\u2010-\u2015\u2212]", "-", unicodedata.normalize('NFKC', text or '')).strip()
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
    IGNORECASE, or None when the text is not one.

    The one boundary rule: only a digit that touches it makes it part of a
    longer number. "VSN123456789", "123456789Jane" and "123-456-789-1" all
    hold it. Where the number itself ends in a letter, no letter may touch.
    """
    core = number_core(text)
    if core is None:
        return None
    before, after = (r"\d" if end.isdigit() else r"[A-Za-z0-9]" for end in (core[0], core[-1]))
    return (rf"(?:\+|\((?=\d+\)))?(?<!{before})"
            + (_SEP + "{0,3}").join(core) + rf"(?!{after})")


def value_pattern(text: str) -> Optional[str]:
    """
    For file names, which cannot hold every character: any value with a digit
    in it, such as a date, whatever stands between its parts.
    """
    parts = re.findall(r"[^\W_]+", unicodedata.normalize('NFKC', text or ''))
    if not re.search(r"\d", "".join(parts)) or len("".join(parts)) < 4:
        return None
    return number_pattern(text) or (
        r"(?<!\d)" + r"[\W_]*".join(map(re.escape, parts)) + r"(?!\d)")


def holds_number(text: str, haystack: str) -> bool:
    pattern = number_pattern(text)
    return bool(pattern and re.search(pattern, haystack, re.IGNORECASE))
