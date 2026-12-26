"""
Text De-identifier
Replaces detected PII in extracted document text with non-identifying labels.

Unlike redaction, the text produced here IS the deliverable — it is what the
user pastes into an AI tool. That raises the stakes on two things: every
selected item must actually be replaced, and a name the OCR misread must not
slip through readable.
"""

import re
import unicodedata
from itertools import product
from typing import Dict, List, Tuple

from case_rules import EXACT, NOT_LOWERCASE, case_mode
from document_text import GAP, normalise, normalise_mapped
from number_forms import number_pattern
from redactor import _PII_SEP, _is_case_sensitive_pii, _pii_visible_in_text, fuzzy_word_match


# A match must not start or end inside a longer alphanumeric run. Plain \b
# fails for variations that begin or end with punctuation ("J. Smith", "S.W."),
# which is why the orchestrator uses lookarounds too.
_LEFT_BOUNDARY = r'(?<![A-Za-z0-9])'
_RIGHT_BOUNDARY = r'(?![A-Za-z0-9])'


def _pattern_for(pii_text: str) -> str:
    """
    Pattern matching one PII string, tolerating the separator variations OCR
    introduces ("Smith - Jones", "smithjones").

    Deliberately mirrors the token handling in redactor._pii_visible_in_text so
    that anything verification would flag as still visible is something this
    pattern would have replaced. If the two drifted apart, correctly processed
    files would start quarantining themselves.
    """
    # A hidden character in the selected name is never required in the text.
    plain = pii_text.replace(GAP, '').strip()
    # Two-letter PII is matched as written even though the combined pattern is
    # compiled IGNORECASE: "(?-i:Do)" replaces the surname Do, not every "do".
    if _is_case_sensitive_pii(plain):
        return '(?-i:' + _spelt(plain) + ')'
    # A name that is also an ordinary word matches in any case except all
    # lowercase: "Young" and "YOUNG" are the name, "young" is the word. The
    # lookahead refuses the exact lowercase spelling; the rest matches as usual.
    if case_mode(plain) == NOT_LOWERCASE:
        word = _spelt(plain.lower())
        return '(?!(?-i:' + word + '))' + word
    tokens = [_spelt(t) for t in re.split(f"(?:{_PII_SEP}|{GAP})+", pii_text.lower()) if t]
    if not tokens:
        return ''
    return f"(?:{_PII_SEP}|{GAP})*".join(tokens)


_APOSTROPHES = "['’‘]"


def _spelt(token: str) -> str:
    """
    One word letter for letter. An apostrophe matches either form, and a
    GAP may stand anywhere: a reader does not see it.
    """
    return f"{GAP}*".join(
        _APOSTROPHES if c in "'’‘" else re.escape(c) for c in token)


def _find(text: str, selected_matches: List, pmap) -> List[Tuple[int, int, str]]:
    """Each selected item in text that normalise() has read: start, end, label."""
    # One entry per string the matcher tells apart: two-letter names match as
    # written (rule 7), so "Li" and "LI" are two entries. The first category
    # seen wins — only structured PII consults the category at all, and a
    # string that detects as two categories is the same value either way.
    unique: Dict[str, Tuple[str, str, str]] = {}
    for match in selected_matches:
        chosen = (getattr(match, 'text', '') or '').strip()
        raw = normalise(chosen).strip()
        plain = raw.replace(GAP, '').strip()
        if len(plain) < 2:
            continue
        category = getattr(match, 'category', '')
        # The map is the authority on what is a person; ask it before replacing
        # a contextual guess like the word "Phone" with "[name]".
        if not pmap.should_replace(chosen, category):
            continue
        # With its gaps: "Zorro<gap>Quill" also matches "Zorro Quill", and
        # "ZorroQuill" does not.
        key = plain if case_mode(plain) == EXACT else raw.lower()
        unique.setdefault(key, (raw, chosen, category))

    # Longest first, so "Billy Bob" is consumed before a lone "Billy" can split
    # it into "[Student] Bob".
    ordered = sorted(unique.values(), key=lambda entry: len(entry[0]), reverse=True)

    alternatives = []
    labels = []
    for raw, chosen, category in ordered:
        pattern = _pattern_for(raw)
        if not pattern:
            continue
        pattern = f'{_LEFT_BOUNDARY}(?:{pattern}){_RIGHT_BOUNDARY}'
        # A number has its own rule for what may touch it.
        number = number_pattern(raw.replace(GAP, ''))
        if number:
            pattern = f'{number}|{pattern}'
        alternatives.append(f'(?P<g{len(labels)}>{pattern})')
        labels.append(pmap.label_for(chosen, category))

    if not alternatives:
        return []

    # ONE pass over the text. A second pass could match inside a label already
    # inserted — a student actually named "Person" would turn "[Person 1]" into
    # "[[Student] 1]" — and single-pass alternation also gives longest-first
    # precedence for free, since alternatives are ordered by length.
    combined = re.compile('|'.join(alternatives), re.IGNORECASE)
    return [(mo.start(), mo.end(), labels[int(mo.lastgroup[1:])])
            for mo in combined.finditer(text)]


def _put_labels(text: str, found: List[Tuple[int, int, str]]) -> str:
    out, done = [], 0
    for start, end, label in found:
        out += [text[done:start], label]
        done = end
    return ''.join(out) + text[done:]


def deidentify_text(text: str, selected_matches: List, pmap) -> Tuple[str, int]:
    """
    Replace every selected PII string in `text` with its label.

    Args:
        text: The extracted document text.
        selected_matches: PIIMatch objects the user chose to remove.
        pmap: A PseudonymMap providing the label for each item.

    Returns:
        (de-identified text, number of replacements made)
    """
    if not text or not selected_matches:
        return text, 0
    # Into the text as detection read it, or a name stored as "So\ufb01a" would
    # not be replaced.
    reading = normalise(text)
    found = _find(reading, selected_matches, pmap)
    return _put_labels(reading, found).replace(GAP, ''), len(found)


def replace_in_original(text: str, selected_matches: List, pmap) -> str:
    """
    The text as it was given, with the same replacements made. Never written
    out: verification reads it, so a fault in normalise() that hides a name
    from replacement cannot hide it from the check as well.
    """
    if not text or not selected_matches:
        return text
    reading, places = normalise_mapped(text)
    return _put_labels(text, [
        (places[start][0], places[end - 1][1], label)
        for start, end, label in _find(reading, selected_matches, pmap)])


def strip_labels(text: str, labels=None) -> str:
    """
    Remove our own inserted labels before verifying.

    Without this, a person genuinely named "Person" would see the label
    "[Person 1]" reported as their name still being visible, quarantining a
    correctly processed file. Only the exact label strings are removed, so
    square brackets that were in the source document still get checked.
    """
    if not text or not labels:
        return text or ''
    pattern = re.compile(
        '|'.join(re.escape(l) for l in sorted(labels, key=len, reverse=True))
    )
    return pattern.sub(' ', text)


_OTHER_APOSTROPHES = '\u02bc\u02bb\u00b4\u2032\uff07'


def _readings(text: str) -> List[str]:
    """
    The text as a person reads it: accents composed, joined letters taken apart.
    What takes no room is read both as nothing and as a space, and so is a soft
    hyphen with the line break after it.

    Not shared with replacement on purpose. If the two ever disagree about how
    a name is stored, this is what stops the file passing.
    """
    # The order matters. What is unseen goes first, so it cannot stand between
    # a hyphen and its line break or an apostrophe and its letter. Folding is
    # last, because it turns U+00B4 into a space and a loose accent.
    readings = []
    for hyphen, unseen in product(('', ' '), repeat=2):
        reading = ''.join(
            unseen if c != '\u00ad' and (
                unicodedata.category(c) == 'Cf' or '\ufe00' <= c <= '\ufe0f' or c == '\u034f')
            else c for c in text)
        reading = re.sub(
            f"\u00ad(?:[\\s\u00ad]*+(?=[^\\W\\d_]|['‘’{_OTHER_APOSTROPHES}`])|\u00ad*+)",
            hyphen, reading)
        reading = re.sub(f"[{_OTHER_APOSTROPHES}`](?=[^\\W\\d_])", "'", reading)
        readings.append(unicodedata.normalize('NFKC', reading))
    return list(dict.fromkeys(readings))


def _without_signs(text: str) -> str:
    """The text with a space for each sign, so "Quill\u00b2" ends where the name does."""
    def keep(c: str) -> bool:
        return (c.isascii() or c in '‘’' or c in _OTHER_APOSTROPHES
                or unicodedata.category(c) in ('Lu', 'Ll', 'Lt', 'Lo', 'Mn', 'Mc', 'Me', 'Nd', 'Cf')
                and not unicodedata.decomposition(c).startswith('<super>'))
    return ''.join(c if keep(c) else ' ' for c in text)


def verify_deidentified(text: str, selected_texts: List[str], labels=None) -> List[str]:
    """
    PII strings still visible in the output, using the same whole-word check as
    redaction verification (never substring — 'Ann' inside 'Annual' is not a
    leak), on every reading of the text.
    """
    text = strip_labels(text, labels)
    haystacks = list(dict.fromkeys(_readings(text) + _readings(_without_signs(text))))
    return [
        pii for pii in selected_texts
        if pii and any(
            len(form.strip()) >= 2 and _pii_visible_in_text(form, haystack)
            for form in _readings(pii) for haystack in haystacks)
    ]


def fuzzy_leftovers(text: str, selected_texts: List[str], labels=None) -> List[str]:
    """
    Near-miss PII surviving in text that came from OCR.

    In redaction a garbled OCR word only means a black box lands imperfectly.
    Here the OCR text is the deliverable, so "Bi11y" would ship readable. Uses
    the identical tolerance rule as OCR redaction (alphabetic, 5+ characters,
    distance 1 up to 7 letters and 2 beyond).
    """
    if not text:
        return []

    words = {
        re.sub(r"[^\w'’]", '', w).lower()
        for w in re.split(r'\s+', strip_labels(text, labels))
    }
    words.discard('')

    leftovers = []
    for pii in selected_texts:
        for token in re.split(_PII_SEP + r"+", (pii or '').strip().lower()):
            if not token.isalpha() or len(token) < 5:
                continue
            # "Kew Primary School" must not flag every later "school", nor
            # "12 Smith Street" every "street".
            if token in _FUZZY_GENERIC_TOKENS:
                continue
            # An exact hit on ONE token of a multi-word value is not a near
            # miss of the value; whole-value visibility is verify_deidentified's
            # job, and a lone surname the user left unticked is their call.
            if any(word != token and fuzzy_word_match(word, token) for word in words):
                leftovers.append(pii.strip())
                break
    return leftovers


_FUZZY_GENERIC_TOKENS = {
    'school', 'primary', 'secondary', 'college', 'clinic', 'centre', 'center',
    'hospital', 'practice', 'academy', 'institute', 'university', 'department',
    'service', 'services', 'psychology', 'medical', 'health', 'group', 'street',
    'road', 'avenue', 'drive', 'court', 'place', 'lane', 'crescent', 'boulevard',
    'terrace', 'close', 'grove', 'highway', 'parade', 'circuit', 'esplanade',
    'north', 'south', 'east', 'west', 'upper', 'lower', 'state', 'public',
    'catholic', 'christian', 'grammar', 'anglican', 'community', 'family',
    'children', 'learning', 'support', 'education', 'district', 'regional',
}
