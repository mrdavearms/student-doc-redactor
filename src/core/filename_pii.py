"""
Removes names from output file names.

School documents are routinely named after the student or a parent, so the
source file name is PII (rule 46). strip_names_from_filename() is the one
function both pathways should call: it works out which names to look for, so
the two services cannot drift apart on it.

Case rule: names of three or more characters match in any case, common words
included (rule 7a's stated exception, because file names are often all
lowercase and hold no prose). Two-letter names match as written (rule 7), so
the surname Do leaves "to do list" alone, and also in capitals, because
"LI_Mei_Report" is a common way to name a file.

Names are also found joined to other words where a capital or a digit marks
the join ("BillyBob2025"), without their accents or apostrophe ("Zoe",
"OBrien"), and with a bare s ("Billys"). A longer ordinary word that merely
contains a name ("Artwork") is left alone.
"""

import re
import unicodedata
from typing import Iterable, List, Optional

from case_rules import EXACT_MAX_LEN
from common_words import COMMON_WORDS
from document_text import without_unseen
from pii_detector import MIN_NAME_LENGTH, _normalise_text, generate_name_variations

_APOSTROPHES = "['\u2018\u2019]"


def strip_names_from_filename(
    stem: str,
    student_name: str,
    parent_names: Iterable[str] = (),
    family_names: Iterable[str] = (),
    organisation_names: Iterable[str] = (),
    other_names: Iterable[str] = (),
) -> str:
    """
    Remove every name the user entered from a filename stem.

    Args:
        stem: Filename without its extension.
        student_name, parent_names, family_names, organisation_names: as
            entered on the Setup screen. Blank entries are ignored.
        other_names: people found in the documents.

    Returns:
        The cleaned stem, or "document" when too little is left.
    """
    return strip_pii_from_filename(stem, _names_to_strip(
        student_name, [*parent_names, *family_names, *other_names], (), organisation_names))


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


# Characters people type or programs write for an apostrophe, and letters that
# Unicode does not treat as an accented form of the plain one.
_FOLD = str.maketrans("\u2018\u2019\u02bc\u02bb\u00b4\u2032`\uff07"
                      "\u2010\u2011\u2012\u2013\u2014"
                      "\u0110\u0111\u0141\u0142\u00d8\u00f8\u0131",
                      "''''''''" "-----" "DdLlOoi")
# Stands where a name was taken out, so what follows still starts a word.
_GAP = "\0"


def _fold(text: str) -> str:
    """Plain letters and marks, one for each character of `text`."""
    folded = []
    for char in text.translate(_FOLD):
        wide = unicodedata.normalize('NFKC', char)
        base = unicodedata.normalize('NFD', wide if len(wide) == 1 else char)[0]
        folded.append(base)
    return "".join(folded)


def _is_ordinary(word: str) -> bool:
    return word.lower() in COMMON_WORDS


def _name_pattern(name: str) -> re.Pattern:
    """A folded name in the ways a file name spells it. Whether a hit stands
    as a word of its own is _name_end's decision."""
    if len(name) <= EXACT_MAX_LEN:
        return re.compile("|".join(map(re.escape, dict.fromkeys([name, name.upper()]))))
    words = [w for w in re.split(r"[\s\-]+", name) if w]
    joined = "".join(words)
    # "BillyBob", unless the initials or halves happen to spell a word.
    can_join = all(len(w.strip(".,'")) >= 2 for w in words) and not _is_ordinary(joined)
    spelt = []
    for word in words:
        # "OBrien" and "O Brien", unless dropping it spells a word.
        optional = "" if _is_ordinary(word.replace("'", "")) else r"|\s|"
        spelt.append(re.escape(word).replace("'", rf"(?:'\s?{optional})"))
    return re.compile((r"[\s\-]*" if can_join else r"[\s\-]+").join(spelt), re.IGNORECASE)


def _is_word_break(text: str, i: int, case_counts: bool) -> bool:
    """Whether a word can end and another begin between text[i-1] and text[i]."""
    if i == 0 or i == len(text):
        return True
    before, after = text[i - 1], text[i]
    if not (before.isalnum() and after.isalnum()):
        return True
    if before.isdigit() != after.isdigit():
        return True                                   # Billy|2025
    if not case_counts:
        return False
    if before.islower() and after.isupper():
        return True                                   # Billy|Bob
    return (before.isupper() and after.isupper()      # IEP|Billy
            and i + 1 < len(text) and text[i + 1].islower())


def _name_end(text: str, hit: re.Match, name: str) -> Optional[int]:
    """Where the name ends, a possessive included, or None when the hit is
    only part of a longer word."""
    # Two letters turn up in capitals and mixed case by chance too often.
    case_counts = len(name) > EXACT_MAX_LEN
    if not _is_word_break(text, hit.start(), case_counts):
        return None
    ends = [hit.end()]
    if (case_counts and text[hit.end():hit.end() + 1].lower() == "s"
            and not _is_ordinary(name + "s")):        # Marks report
        ends.insert(0, hit.end() + 1)
    return next((e for e in ends if _is_word_break(text, e, case_counts)), None)


def _cut_name(text: str, name: str) -> str:
    """`text` with every occurrence of `name` replaced by a gap."""
    name = _fold(unicodedata.normalize('NFC', name))
    folded, pattern = _fold(text), _name_pattern(name)
    kept, done, pos = [], 0, 0
    while hit := pattern.search(folded, pos):
        end = _name_end(folded, hit, name)
        if end is None or hit.end() == hit.start():
            pos = hit.start() + 1
            continue
        kept += [text[done:hit.start()], _GAP]
        done = pos = end
    return "".join(kept) + text[done:]


def strip_pii_from_filename(stem: str, name_variations: List[str]) -> str:
    """
    Remove these exact strings from a filename stem, preserving document-type
    words. Prefer strip_names_from_filename, which also works out the strings.

    Args:
        stem: Filename without extension (e.g. "Joe Bloggs DIP Vineland Report 2025")
        name_variations: List of name strings to strip (student, parents, family).
                         Two-letter entries match as written or in capitals;
                         single characters are ignored.

    Returns:
        Cleaned stem, or "document" if the result is too short to be meaningful.
    """
    if not name_variations:
        return stem

    # Normalize underscores → spaces so word boundaries work on "Surname_First_..." format.
    # NFC because macOS can store "ë" in a file name as two characters.
    result = unicodedata.normalize('NFC', without_unseen(stem)).replace('_', ' ')

    # Sort longest-first: strip "Joe Bloggs" before "Joe" to avoid orphaned fragments
    for variation in sorted(name_variations, key=len, reverse=True):
        if len(variation) >= MIN_NAME_LENGTH:
            result = _cut_name(result, variation)
    result = result.replace(_GAP, '')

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
