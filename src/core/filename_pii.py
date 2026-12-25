"""
Removes names from output file names.

School documents are routinely named after the student or a parent, so the
source file name is PII (rule 46). strip_names_from_filename() is the one
function both pathways should call: it works out which names to look for, so
the two services cannot drift apart on it.

Case rule: names of three or more characters match in any case, common words
included (rule 7a's stated exception, because file names are often all
lowercase and hold no prose). Two-letter names match exactly as written
(rule 7), so the surname Do leaves "to do list" alone.
"""

import re
import unicodedata
from typing import Iterable, List

from case_rules import EXACT_MAX_LEN
from pii_detector import MIN_NAME_LENGTH, _normalise_text, generate_name_variations

_APOSTROPHES = "['\u2018\u2019]"


def strip_names_from_filename(
    stem: str,
    student_name: str,
    parent_names: Iterable[str] = (),
    family_names: Iterable[str] = (),
    organisation_names: Iterable[str] = (),
) -> str:
    """
    Remove every name the user entered from a filename stem.

    Args:
        stem: Filename without its extension.
        student_name, parent_names, family_names, organisation_names: as
            entered on the Setup screen. Blank entries are ignored.

    Returns:
        The cleaned stem, or "document" when too little is left.
    """
    return strip_pii_from_filename(stem, _names_to_strip(
        student_name, parent_names, family_names, organisation_names))


def _names_to_strip(student_name, parent_names, family_names, organisation_names) -> List[str]:
    """Every written form, and every single word, of each name."""
    names: List[str] = []
    # Nicknames are redacted in the document for the student only.
    people = [(student_name, True)]
    people += [(name, False) for name in [*parent_names, *family_names]]
    for person, is_student in people:
        person = _normalise_text(person or '').strip()   # as detection does
        if not person:
            continue
        variations, nicknames = generate_name_variations(
            person, include_nicknames=is_student)
        names += variations + nicknames
        names += [w for w in (p.strip(',.;()') for p in person.split())
                  if len(w) >= MIN_NAME_LENGTH]
    for org in organisation_names:
        org = _normalise_text(org or '').strip()
        if org:
            names.append(org)
            names += [w for w in org.split() if len(w) >= 3]
    return list(dict.fromkeys(names))


def _name_pattern(name: str) -> re.Pattern:
    """`name` as a whole word, with either kind of apostrophe."""
    body = re.escape(name).replace("'", _APOSTROPHES)
    # Not \b: a form ending in a full stop ("J.B.") has no \b after it.
    return re.compile(r'(?<!\w)' + body + r'(?!\w)',
                      0 if len(name) <= EXACT_MAX_LEN else re.IGNORECASE)


def strip_pii_from_filename(stem: str, name_variations: List[str]) -> str:
    """
    Remove these exact strings from a filename stem, preserving document-type
    words. Prefer strip_names_from_filename, which also works out the strings.

    Args:
        stem: Filename without extension (e.g. "Joe Bloggs DIP Vineland Report 2025")
        name_variations: List of name strings to strip (student, parents, family).
                         Two-letter entries match only as written; single
                         characters are ignored.

    Returns:
        Cleaned stem, or "document" if the result is too short to be meaningful.
    """
    if not name_variations:
        return stem

    # Normalize underscores → spaces so word boundaries work on "Surname_First_..." format.
    # NFC because macOS can store "ë" in a file name as two characters.
    result = unicodedata.normalize('NFC', stem).replace('_', ' ')

    # Sort longest-first: strip "Joe Bloggs" before "Joe" to avoid orphaned fragments
    for variation in sorted(name_variations, key=len, reverse=True):
        if len(variation) >= MIN_NAME_LENGTH:
            result = _name_pattern(variation).sub('', result)

    # Remove possessive remnants: "Joe's" → "'s" → ""
    result = re.sub(_APOSTROPHES + r"s\b", '', result)

    # Collapse runs of spaces
    result = re.sub(r' {2,}', ' ', result)

    # Remove empty brackets left by name removal: "( )", "[]", "(  )"
    result = re.sub(r'\(\s*\)', '', result)
    result = re.sub(r'\[\s*\]', '', result)

    # Collapse double separators: "Plan -  - Report" or "Plan - - Report" → "Plan - Report"
    result = re.sub(r'(\s*-\s*){2,}', ' - ', result)

    # Remove orphaned separator before an opening bracket: "Plan - (T1 2024)" → "Plan (T1 2024)"
    result = re.sub(r'\s*-\s*(?=[\(\[])', ' ', result)

    # Strip leading/trailing separators and whitespace
    result = result.strip(' -_,.')

    # Final space normalise
    result = re.sub(r' {2,}', ' ', result).strip()

    # Fallback: if result is empty or too short to be a real name, use generic label
    if len(result) < 3:
        return 'document'

    return result
