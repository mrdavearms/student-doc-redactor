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
from document_text import is_unseen, without_unseen
from number_forms import value_pattern
from pii_detector import MIN_NAME_LENGTH, _normalise_text, generate_name_variations
from pii_orchestrator import _NAME_TITLES
from role_labels import is_job_title

_APOSTROPHES = "['\u2018\u2019]"


def strip_names_from_filename(
    stem: str,
    student_name: str,
    parent_names: Iterable[str] = (),
    family_names: Iterable[str] = (),
    organisation_names: Iterable[str] = (),
    other_names: Iterable[str] = (),
    exact: Iterable[str] = (),
    values: Iterable[str] = (),
) -> str:
    """
    Remove every name the user entered from a filename stem.

    Args:
        stem: Filename without its extension.
        student_name, parent_names, family_names, organisation_names: as
            entered on the Setup screen. Blank entries are ignored.
        other_names: people found in the documents.
        exact: other text to remove, whole and never word by word.
        values: numbers and dates to remove, however they are spaced.

    Returns:
        The cleaned stem, or "document" when too little is left.
    """
    names = _names_to_strip(
        student_name, [*parent_names, *family_names, *other_names], (), organisation_names)
    names += [text for e in exact for text in _spellings(e)]
    # All found in the name as it is, then taken out together: one that goes
    # first could break up another that shares digits with it.
    stem = _plain_digits(stem)
    hits = [hit.span() for pattern in filter(None, map(value_pattern, values))
            for hit in re.finditer(pattern, stem, re.IGNORECASE)]
    taken = {i for start, end in hits for i in range(start, end)}
    stem = "".join(' ' if i in taken else c for i, c in enumerate(stem))
    return strip_pii_from_filename(stem, names)


# Two-letter words of file names. Any other two letters that spell a person's
# name are taken for it in any case ("li report"); for these, see rule 7.
_SHORT_WORDS = frozenset(
    "ad ah am an as at be by de do dr eg go ha he hi id ie if in is it la le ma me mr ms my "
    "no of oh ok on or pa pe re so st to tv up us vs we".split())


def _plain_digits(stem: str) -> str:
    """Full-width and other digits as ordinary ones, one for one."""
    return "".join(str(unicodedata.digit(c)) if c.isdigit() else c for c in stem)


def holds_name(stem: str, people: Iterable[str] = (), entries: Iterable[str] = (),
               values: Iterable[str] = ()) -> bool:
    """
    Whether a stem may still name somebody, after stripping. The caller then
    does not use it at all, so in doubt this says yes. It is stricter than the
    stripping: any one word of a name counts, in any case, also run together
    with other words ("billyreport").

    An everyday word that merely contains a name ("annual", for Ann) does not
    count, or hardly any file could keep its name. Nor does a title or a role.

    Args:
        people: names entered or found.
        entries: text added by hand. Any word of it counts, two-letter ones and
            titles too.
        values: numbers and dates, in any spacing.
    """
    if any(re.search(pattern, _plain_digits(stem), re.IGNORECASE)
           for pattern in filter(None, map(value_pattern, values))):
        return True
    looked_for = {w for name in people for w in _every_word(name)
                  if w.lower() not in _SHORT_WORDS and w.lower().strip('.') not in _NAME_TITLES
                  and not is_job_title(w)}
    looked_for |= {w for entry in entries for w in _every_word(entry)}
    looked_for = {re.sub(r"[\W_]+", "", _fold(w).lower()) for w in looked_for}
    looked_for = {n for n in looked_for if len(n) >= MIN_NAME_LENGTH}
    return any(_word_holds(word, name, looked_for) for word in _stem_words(stem) for name in looked_for)


def _stem_words(stem: str) -> set:
    """Its words in lowercase, as written and split where a capital starts one."""
    text = unicodedata.normalize('NFC', stem).replace('_', ' ')
    words = set()
    for reading in (_without_hidden(text)[0],
                    "".join(' ' if is_unseen(c) else c for c in text)):
        reading = _fold(reading)
        for written in (reading, reading.replace("'", ""), reading.replace("-", "")):
            words |= {w.lower() for w in re.findall(r"[^\W\d_]+", written)}
            words |= {w.lower() for w in re.findall(
                r"[^\W\d_a-z]?[a-z]+|[^\W\d_a-z]+(?![a-z])", written)}
    return words


def _word_holds(word: str, name: str, names: Iterable[str] = ()) -> bool:
    if word in (name, name + "s"):
        return word == name or not _is_ordinary(word)
    if len(name) <= EXACT_MAX_LEN or name not in word or _is_ordinary(word):
        return False
    if not _is_ordinary(name):
        return True
    # An everyday word as a name counts when all the rest is everyday words or
    # names too ("willreport", "willsmithreport").
    return any(_made_of_words(word[:hit.start()], names) and _made_of_words(word[hit.start() + len(name):], names)
               for hit in re.finditer(f"(?={re.escape(name)})", word))


def _made_of_words(text: str, names: Iterable[str]) -> bool:
    """Whether text is nothing but everyday words and these names, run together."""
    reached = {0}
    for end in range(1, len(text) + 1):
        if any(text[start:end] in names or _is_ordinary(text[start:end]) for start in reached):
            reached.add(end)
    return len(text) in reached


def _every_word(entry: str) -> List[str]:
    """Each word of some text, whole ("D'Arcy", "Al-Amin") and in its parts."""
    words: List[str] = []
    for spelt in _spellings(entry):
        for word in spelt.split():
            words += [word.strip(".,;:!?()[]{}<>'\""), *re.split(r"[\W_]+", word)]
    return [w for w in dict.fromkeys(words) if len(w) >= MIN_NAME_LENGTH]


def _spellings(name: Optional[str]) -> List[str]:
    """
    An entered name as detection reads it. A character that takes no room may
    have been pasted in with it, inside a word or where a space should be.
    """
    name = name or ''
    readings = [without_unseen(name),
                "".join(c for c in name if not is_unseen(c)),
                "".join(' ' if is_unseen(c) else c for c in name)]
    return [r for r in dict.fromkeys(_normalise_text(r).strip() for r in readings) if r]


def _names_to_strip(student_name, parent_names, family_names, organisation_names) -> List[str]:
    """Every written form, and every single word, of each name."""
    names: List[str] = []
    # Nicknames are redacted in the document for the student only.
    people = [(student_name, True)]
    people += [(name, False) for name in [*parent_names, *family_names]]
    for person, is_student in [(s, flag) for name, flag in people for s in _spellings(name)]:
        variations, nicknames = generate_name_variations(
            person, include_nicknames=is_student)
        names += variations + nicknames
        names += [w for w in (p.strip(',.;()') for p in person.split())
                  if len(w) >= MIN_NAME_LENGTH]
    for org in (s for name in organisation_names for s in _spellings(name)):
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


def _without_hidden(text: str):
    """
    `text` with the characters that take no room left out, and where each
    remaining character starts and ends in `text`. A letter and an accent that
    one of them kept apart become one character again.
    """
    chars, places = [], []
    for i, char in enumerate(text):
        if is_unseen(char):
            continue
        if chars and unicodedata.combining(char):
            joined = unicodedata.normalize('NFC', chars[-1] + char)
            if len(joined) == 1:
                chars[-1], places[-1] = joined, (places[-1][0], i + 1)
                continue
        chars.append(char)
        places.append((i, i + 1))
    return "".join(chars), places


def _find_name(text: str, name: str):
    """(start, end) of every place `name` stands as a word of its own."""
    folded, pattern, pos = _fold(text), _name_pattern(name), 0
    while hit := pattern.search(folded, pos):
        end = _name_end(folded, hit, name)
        if end is None or hit.end() == hit.start():
            pos = hit.start() + 1
            continue
        yield hit.start(), end
        pos = end


def _cut_name(text: str, name: str) -> str:
    """
    `text` with every occurrence of `name` replaced by a gap. A character that
    takes no room is read both ways: as nothing ("Qui|ll") and as the space
    between two words ("quill|report").
    """
    name = _fold(unicodedata.normalize('NFC', name))
    joined, places = _without_hidden(text)
    spans = [(places[start][0], places[end - 1][1]) for start, end in _find_name(joined, name)]
    if len(joined) != len(text):
        spaced = "".join(' ' if is_unseen(c) else c for c in text)
        spans += _find_name(spaced, name)
    kept, done = [], 0
    for start, end in sorted(spans):
        if end > done:
            kept += [text[done:max(start, done)], _GAP]
            done = end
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
    result = unicodedata.normalize('NFC', stem).replace('_', ' ')

    # Sort longest-first: strip "Joe Bloggs" before "Joe" to avoid orphaned fragments
    variations = sorted(
        {s for v in name_variations for s in _spellings(v) if len(s) >= MIN_NAME_LENGTH},
        key=lambda v: (-len(v), v))
    before = None
    while result != before:   # taking one name out can join the halves of another
        before = result
        for variation in variations:
            result = _cut_name(result, variation)
        result = _without_hidden(result.replace(_GAP, ''))[0]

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
