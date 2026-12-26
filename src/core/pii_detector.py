"""
PII Detection Engine
Detects personally identifiable information using regex patterns and contextual rules.
"""

import re
import unicodedata
from typing import Dict, Iterator, List, Tuple
from dataclasses import dataclass, replace
from nickname_map import NICKNAME_MAP, REVERSE_NICKNAME_MAP
from case_rules import EXACT, case_mode, name_pattern
from common_words import COMMON_WORDS
from number_forms import NINE_DIGITS


def _normalise_text(text: str) -> str:
    """NFKC normalise and replace smart quotes with ASCII equivalents."""
    text = unicodedata.normalize('NFKC', text)
    text = text.replace('\u2018', "'").replace('\u2019', "'")
    text = text.replace('\u201C', '"').replace('\u201D', '"')
    return text

@dataclass
class PIIMatch:
    """Represents a detected PII item"""
    text: str
    category: str
    confidence: float  # 0.0 to 1.0
    page_num: int
    line_num: int
    context: str  # Surrounding text for display
    source: str = 'regex'  # Detection source: 'regex', 'presidio'
    bbox: Tuple[float, float, float, float] = None  # Bounding box coordinates (x0, y0, x1, y1)
    # Typed in by hand while looking at ANOTHER document and added to this one
    # too, so nobody has said it is in here.
    added_everywhere: bool = False

    @property
    def confidence_label(self) -> str:
        """Map numeric confidence to display label"""
        if self.confidence >= 0.8:
            return 'high'
        elif self.confidence >= 0.5:
            return 'medium'
        else:
            return 'low'


# Capitalised words that follow "Parent" in school documents without naming a
# parent: "Parent Teacher Interview", "Parent Information Evening", "Parent
# Portal", "Parent Helper". A capture whose first or last word is one of these
# is an event or a role, not a person.
_EVENT_WORDS = {
    'teacher', 'teachers', 'information', 'interview', 'interviews', 'portal',
    'contact', 'contacts', 'meeting', 'meetings', 'evening', 'night', 'morning',
    'helper', 'helpers', 'volunteer', 'volunteers', 'session', 'sessions',
    'feedback', 'survey', 'email', 'phone', 'signature', 'consent', 'workshop',
    'conference', 'group', 'support', 'liaison', 'engagement', 'involvement',
    'communication', 'newsletter', 'handbook', 'payment', 'payments', 'access',
    'login', 'account', 'form', 'forms', 'name', 'details', 'declaration',
    'agreement', 'report', 'reports', 'comment', 'comments', 'concern',
    'concerns', 'request', 'response', 'education', 'program', 'programs',
    'network', 'association', 'committee', 'council', 'representative',
}


# Words a user might type into the parent/family boxes that are not names.
_ENTERED_NAME_STOPWORDS = {
    'the', 'and', 'family', 'families', 'mum', 'mom', 'dad', 'mother', 'father',
    'parent', 'parents', 'guardian', 'carer', 'nan', 'nana', 'pop', 'grandma',
    'grandpa', 'grandmother', 'grandfather', 'aunty', 'auntie', 'aunt', 'uncle',
    'step', 'brother', 'sister', 'sibling', 'partner', 'of', 'or',
}


def _is_event_phrase(name: str) -> bool:
    tokens = name.lower().split()
    return bool(tokens) and (tokens[0] in _EVENT_WORDS or tokens[-1] in _EVENT_WORDS)


# Words that must never be extracted as a person name from contextual detection.
# Stored at module level for O(1) lookup on every match.
_CONTEXTUAL_NAME_EXCLUDE = {
    # Titles
    'dr', 'mr', 'mrs', 'ms', 'miss',
    # Family relationship words — these are roles, not names
    'dad', 'mum', 'mom', 'mother', 'father',
    'brother', 'sister', 'sibling',
    'guardian', 'parent', 'partner', 'carer', 'caregiver',
    'nan', 'nana', 'grandmother', 'grandfather', 'grandma', 'grandpa',
    # Articles, prepositions
    'the', 'and', 'or', 'of', 'in', 'on', 'at', 'to', 'for',
    'with', 'from', 'by', 'as',
    # Auxiliary verbs
    'is', 'are', 'was', 'were', 'been', 'be',
    'have', 'has', 'had', 'do', 'does', 'did',
    'will', 'would', 'should', 'can', 'could',
    'may', 'might', 'must', 'shall',
    # Common English words that are also nicknames (false positive risk)
    'art', 'max', 'don', 'pat', 'ray', 'ted', 'rob', 'bob',
    'rick', 'dick', 'rich', 'bill', 'sue', 'reg', 'ron', 'len',
    'belle', 'penny', 'cam', 'con', 'cal', 'gen', 'dom',
}


# Two-letter names are real names. "Jo", "Al", "Di" and the surnames Li, Wu,
# Ng, Xu, Vo, Vu, Do, Le, Ho, Lu, Hu, Su, Yu, He, Ma, An are all common in
# Australian schools, and until September 2026 every one of them was silently
# dropped by a three-character minimum — so a student named "Mei Li" had "Li"
# visible in every output, including "Mr Li" and "Li's". They are kept, but
# matched CASE-SENSITIVELY: "Do" the surname, never "do" the verb; "He" the
# surname, never "he" the pronoun. Longer names stay case-insensitive.
MIN_NAME_LENGTH = 2


# document_text.GAP, which cannot be imported here: it imports this module.
GAP = "\u200b"


def match_flags(text: str) -> int:
    """
    `re` flags for matching one PII string. The rule itself lives in
    case_rules.case_mode; a NOT_LOWERCASE word is matched ignoring case here
    and its all-lowercase hits are dropped by the orchestrator (case_allows).
    """
    return 0 if case_mode(text) == EXACT else re.IGNORECASE


def name_hits(name: str, text: str) -> Iterator[Tuple[int, int, str]]:
    """
    Every place the name is in `text`: start, end, and the text to offer for
    it. That is what the page says, or the name itself where the page has it
    in another form (case_rules.name_pattern: "Quill-" / "feather").
    """
    words = tuple(name.split())
    if not words:
        return
    # "zorroquill", but never "al" for the initials of A. L.
    plain = all(len(w) >= 3 and w.isalpha() for w in words)
    if GAP in text:
        between, unseen = f"(?:[^\\S\\n]|{GAP})" + ("*" if plain else "+"), GAP
    else:
        between, unseen = r"[^\S\n]*" if plain else " ", ""
    for hit in re.finditer(name_pattern(words, between, unseen=unseen), text, match_flags(name)):
        found = hit.group().replace(GAP, "")
        if found.lower() != name.lower():
            found = name.lower() if found.islower() else name
        yield hit.start(), hit.end(), found

# Leading titles are not part of a name. A parent typed as "Mr John Bob" must
# still find "John Bob" and "John" in the text.
_NAME_HONORIFICS = {'mr', 'mrs', 'ms', 'miss', 'mx', 'dr', 'prof', 'professor',
                    'sir', 'rev', 'fr', 'sr', 'br'}
# A title and the capitalised word after it: "Mr Vo", "MRS O'BRIEN".
_TITLED_NAME = re.compile(
    r"(?<![A-Za-z0-9])"
    + r"(?P<title>Mr|MR|Mrs|MRS|Ms|MS|Miss|MISS|Mx|MX|Dr|DR|Prof(?:essor)?|PROF(?:ESSOR)?)"
    + r"\.?[^\S\n]+(?P<name>[^\W\d_]+(?:(?:'(?!s\b)|-)[^\W\d_]+)*)"
    # "Mr Minh Vo": the word after it may be the surname.
    + r"(?:(?=(?P<gap>[^\S\n]+)(?P<last>[^\W\d_]+(?:(?:'(?!s\b)|-)[^\W\d_]+)*)))?")
_MONTHS = {'january', 'february', 'march', 'april', 'may', 'june', 'july', 'august',
           'september', 'october', 'november', 'december'}
# "2 Smith Dr Kew" is a street. "12 March Dr Ng rang" is not.
_STREET_BEFORE = re.compile(
    r"\d[A-Za-z]?\s+(?!(?:" + "|".join(_MONTHS) + r")\b)(?:[A-Z][\w'-]*\s+){1,3}$",
    re.IGNORECASE)
# What follows a title without being anybody's name: a form's own labels.
_NOT_AFTER_TITLE = _NAME_HONORIFICS | {
    'name', 'names', 'surname', 'first', 'last', 'family', 'given', 'preferred',
    'signature', 'phone', 'email', 'address', 'title', 'other'}
# "Miss" the verb, mostly in headings.
_NOT_AFTER_MISS = _MONTHS | {
    'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday',
    'school', 'class', 'classes', 'out', 'any', 'the', 'a', 'an', 'you', 'your',
    'no', 'this', 'that', 'lunch', 'recess', 'work', 'lessons'}
_NOT_AFTER_PROF = {'development', 'learning', 'practice', 'standards'}
# Lowercase surname particles: "Jan van der Berg" has the surname "van der
# Berg", not "Berg" alone (though "Berg" is kept as well).
_SURNAME_PARTICLES = {'van', 'von', 'der', 'den', 'de', 'del', 'della', 'di',
                      'da', 'du', 'la', 'le', 'ten', 'ter', 'al', 'el', 'bin',
                      'binte', 'ibn', 'st', 'mac', 'mc', 'o'}
# A letter, then letters, apostrophes, full stops or hyphens: O'Brien,
# Smith-Jones, St., Zoë. Anything else ("(mother)", "12") is not a name token.
_NAME_TOKEN = re.compile(r"[^\W\d_](?:[^\W\d_]|['’.\-])*")


def generate_name_variations(name: str, preserve_short_name: str = None,
                             include_nicknames: bool = False) -> tuple:
    """Generate name variations for detection. Standalone version for use by orchestrator.

    Handles the ways names are actually written: a leading title ("Mr John
    Bob"), "Surname, First" class-list order, hyphenated names (each half is a
    variation, since reports routinely use one half of a double-barrelled
    surname), lowercase particles ("van der Berg"), and middle names ("Billy
    Robert Bob" is written "Billy Bob" in the body of the report).

    Returns:
        Tuple of (variations_list, nickname_list). nickname_list is empty unless
        include_nicknames=True.
    """
    name = name.strip()
    if not name:
        return [], []
    variations = [name]

    # "Smith, John" → "John Smith" for the purpose of finding first/last.
    core = name
    if ',' in name and len(name.split(',')) == 2:
        surname_part, given_part = (p.strip() for p in name.split(','))
        if surname_part and given_part:
            core = f"{given_part} {surname_part}"
            variations.append(core)

    # Drop titles and anything that is not a name-like token.
    parts = [p.strip(',') for p in core.split()]
    while parts and parts[0].lower().rstrip('.') in _NAME_HONORIFICS:
        parts = parts[1:]
    parts = [p for p in parts if _NAME_TOKEN.fullmatch(p)]
    stripped = ' '.join(parts)
    if stripped and stripped != name:
        variations.append(stripped)

    if len(parts) >= 2:
        first = parts[0]
        # Surname = the last token plus any lowercase particles before it.
        last_start = len(parts) - 1
        while last_start > 1 and parts[last_start - 1].lower() in _SURNAME_PARTICLES:
            last_start -= 1
        last = ' '.join(parts[last_start:])
        last_word = parts[-1]
        # A bare initial ("P." in "P. Raman") is not a name on its own.
        if len(first.rstrip('.')) >= 2:
            variations.append(first)
        if len(last_word.rstrip('.')) >= 2:
            variations.append(last)
            if last != last_word:
                variations.append(last_word)
        if last_start > 1:
            # Middle names are dropped in running text: "Billy Robert Bob"
            # is written "Billy Bob".
            variations.append(f"{first} {last}")
        variations.append(f"{first[0]}. {last}")
        variations.append(f"{first} {last_word[0]}.")
        variations.append(f"{first[0]}.{last_word[0]}.")
        # Full initials string (e.g. "JS" for "Jane Smith")
        initials = ''.join(p[0] for p in parts)
        if len(initials) >= 3:
            variations.append(initials)
        # Each half of a hyphenated name: "Smith-Jones" is written as
        # "Smith" or "Jones" as often as in full.
        for token in (first, last_word):
            if '-' in token:
                variations.extend(h for h in token.split('-') if h)
    elif len(parts) == 1 and '-' in parts[0]:
        variations.extend(h for h in parts[0].split('-') if h)

    # Nickname expansion
    nickname_vars = []
    if include_nicknames:
        for part in parts:
            part_lower = part.lower()
            # Formal -> nicknames
            if part_lower in NICKNAME_MAP:
                nickname_vars.extend(NICKNAME_MAP[part_lower])
            # Nickname -> formal names
            if part_lower in REVERSE_NICKNAME_MAP:
                nickname_vars.extend(REVERSE_NICKNAME_MAP[part_lower])

    # Filter main variations
    preserve = preserve_short_name or name
    variations = [v for v in variations if len(v) >= MIN_NAME_LENGTH or v == preserve]
    variations = list(dict.fromkeys(v.strip() for v in variations if v.strip()))

    # Filter nicknames: min 3 chars and not a common word
    filtered_nicks = []
    if include_nicknames and nickname_vars:
        filtered_nicks = [n for n in set(nickname_vars)
                          if len(n) >= 3 and n.lower() not in _CONTEXTUAL_NAME_EXCLUDE
                          and n.lower() not in _NICKNAME_CALENDAR_EXCLUDE]
    return variations, filtered_nicks


# Nicknames that are also month or weekday abbreviations. "Dec" for Declan
# flagged every "Dec 2024" in a report at medium confidence, ticked by
# default. "Jan" is kept: it is a common given name in its own right.
_NICKNAME_CALENDAR_EXCLUDE = {
    'feb', 'mar', 'apr', 'jun', 'jul', 'aug', 'sep', 'sept', 'oct', 'nov',
    'dec', 'mon', 'tue', 'tues', 'wed', 'thu', 'thur', 'thurs', 'fri', 'sat',
    'sun',
}


class PIIDetector:
    """Detects PII in text using pattern matching and contextual analysis"""

    # Australian phone number patterns.
    # The dotted variants carry (?<!\d\.) / (?!\d) guards so they cannot match
    # inside a longer digit run (e.g. a version string "2.04.1234.5678").
    PHONE_PATTERNS = [
        r'\+61[\s\-]*(?:\(0\)[\s\-]*)?4\d{2}[\s\-]*\d{3}[\s\-]*\d{3}',   # +61 412 345 678 (intl mobile)
        r'\+61[\s\-]*(?:\(0\)[\s\-]*)?[2-478][\s\-]*\d{4}[\s\-]*\d{4}',  # +61 2 1234 5678
        r'0[2-478][\s\-]*\d{4}[\s\-]*\d{4}',            # 02 1234 5678
        r'(?<!\d\.)0[2-478]\.\d{4}\.\d{4}(?!\d)',       # 02.1234.5678
        r'\(0[2-478]\)[\s\-]*\d{4}[\s\-]*\d{4}',        # (02) 1234 5678
        r'04\d{2}[\s\-]*\d{3}[\s\-]*\d{3}',             # 0412 345 678
        r'(?<!\d\.)04\d{2}\.\d{3}\.\d{3}(?!\d)',        # 0412.345.678
        r'04\d{8}',                                      # 0412345678
    ]

    # Email pattern
    EMAIL_PATTERN = r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b'

    # The two sides of an @ whose address is cut over a line end: "zq.home@" /
    # "example.com", "exam-" / "ple.com". A space before the @ counts only
    # after something no ordinary word has ("zq.home @", not "you @"). With
    # a space beside the @, or the @ first on its line, the end must be one
    # that addresses have (_EMAIL_END): "4 @ the.library" is a place to meet.
    # A capitalised word and a hyphen above it ("Parent-") are not part of it.
    _EMAIL_BEFORE = re.compile(
        r'(?:(?<![A-Za-z0-9._%+-])(?![A-Z][a-z]*-)[A-Za-z0-9._%+-]*-\n[^\S\n]*)?'
        r'(?:(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,64}(?:\n[^\S\n]*)?'
        r'|(?<![A-Za-z0-9._%+-])[A-Za-z0-9%+-]*[._\d][A-Za-z0-9._%+-]*[^\S\n]*)\Z')
    _LABEL = r'[A-Za-z0-9]+(?:-(?:\n[^\S\n]*)?[A-Za-z0-9]+)*'
    _DOT = (r'(?:\.(?:\n[^\S\n]*(?=(?:com|org|net|edu|gov|asn|id|au)\b))?'
            r'|\n[^\S\n]*\.(?=[a-z]))')
    _EMAIL_AFTER = re.compile(
        rf'[^\S\n]*(?:\n[^\S\n]*)?{_LABEL}(?:{_DOT}{_LABEL})*{_DOT}[A-Za-z]{{2,}}\b')
    _EMAIL_END = re.compile(r'\.\s*(?:com|org|net|edu|gov|asn|id|info|biz|io|co|au|nz|uk)$', re.I)

    # Street-type suffixes for the FULL address pattern (anchored by state+postcode,
    # so ambiguity is not a risk there).
    STREET_TYPES = (
        r'Street|St|Road|Rd|Avenue|Ave|Drive|Dr|Court|Ct|Place|Pl|Lane|Ln|Way|'
        r'Crescent|Cres|Boulevard|Blvd|Terrace|Tce|Close|Cl|Grove|Gr|Highway|Hwy|'
        r'Parade|Pde|Circuit|Cct|Loop|Rise|Vale|Mews|Esplanade|Esp'
    )

    # Optional unit/flat prefix: "Unit 3/", "Flat 2 ", "3/"
    UNIT_PREFIX = r'(?:(?:Unit|Flat|Apt|Apartment)\s+)?(?:\d+[A-Za-z]?\s*/\s*)?'

    # Full Australian address: needs street type + suburb + state + postcode
    ADDRESS_PATTERN = (
        UNIT_PREFIX
        + r'\d+\s+[A-Za-z\s]+(?:' + STREET_TYPES + r'),?\s+[A-Za-z\s]+,?\s+'
        # The state is matched case-SENSITIVELY inside an otherwise
        # case-insensitive pattern. With a global IGNORECASE, "in place under
        # the Disability Discrimination Act 1992" was an address: "place" the
        # street type, "Act" the state, "1992" the postcode. Legislation
        # citations are routine in psychologists' reports.
        + r'(?-i:VIC|Vic|NSW|Nsw|QLD|Qld|SA|WA|TAS|Tas|NT|ACT|Victoria|New South Wales|Queensland|'
        + r'South Australia|Western Australia|Tasmania|Northern Territory|'
        + r'Australian Capital Territory)\s+\d{4}'
    )

    # "Year 9 English" above "Court Report" above "ACT 2024": a street word that
    # is also an ordinary one starts the line, and the postcode is a year (a
    # real one in New South Wales).
    _HEADINGS = re.compile(
        r'\n\s*(?:Court|Place|Way|Close|Grove|Loop|Rise|Vale|Dr)\b(?!,|[^\S\n]*\n)'
        r'(?![\s\S]*(?:NSW|Nsw|New South Wales)\s)[\s\S]*(?:19|20)\d\d$')

    # The same over two or three lines. Case matters here, and the number and
    # the street's name stay on one line: "Year 4" above "Brown Street School"
    # is not number 4.
    _CUT_ADDRESS = re.compile(
        r'(?<![\w/])' + UNIT_PREFIX + r"\d+[A-Za-z]?[^\S\n]+(?:[A-Z][\w']*\s+){1,3}"
        r'(?:' + STREET_TYPES + r")\b,?\s+(?:[A-Z][\w']*,?\s+){1,3}"
        r'(?:VIC|Vic|NSW|Nsw|QLD|Qld|SA|WA|TAS|Tas|NT|ACT|Victoria|New South Wales|Queensland|'
        r'South Australia|Western Australia|Tasmania|Northern Territory|'
        r'Australian Capital Territory)\s+\d{4}\b')

    # ── Street-only address (no state/postcode) — medium confidence ──
    # Deliberately case-SENSITIVE, and split into two street-type classes:
    #   _STREET_FREE     unambiguous nouns — may be followed by anything
    #   _STREET_ANCHORED abbreviations + words that are common English nouns
    #                    ("Court", "Place", "Rise", "Dr") — must be followed by
    #                    a comma, full stop, or end of line.
    # Without that split, report language like "2 Specialists Dr Jones" and
    # "12 Point Rise in reading fluency" is flagged as an address and silently
    # redacted via the Accept-All path.
    _STREET_FREE = (
        r'Street|Road|Avenue|Drive|Lane|Crescent|Boulevard|Terrace|Highway|'
        r'Parade|Circuit|Esplanade|Mews'
    )
    _STREET_ANCHORED = (
        r'St|Rd|Ave|Dr|Ln|Cres|Blvd|Tce|Hwy|Pde|Cct|'
        r'Court|Place|Close|Grove|Way|Rise|Vale|Loop|Ct|Pl|Cl|Gr'
    )
    # At most two leading capitalised words. The FIRST may be a stop-word so
    # genuine names like "12 The Esplanade" work; the SECOND may not, which is
    # what rejects "8 On The Rise".
    _STREET_LEAD = (
        r'\d+\s+[A-Z][A-Za-z]*'
        r'(?:\s+(?!(?:The|On|In|At|Of|And|To|For|A|An)\b)[A-Z][A-Za-z]*){0,1}\s+'
    )
    STREET_ONLY_PATTERN = (
        r'\b' + UNIT_PREFIX + _STREET_LEAD + r'(?:' + _STREET_FREE + r')\b'
        + r'|\b' + UNIT_PREFIX + _STREET_LEAD + r'(?:' + _STREET_ANCHORED + r')(?=[,.]|\s*$)'
    )

    # Medicare number pattern
    MEDICARE_PATTERN = r'\b\d{4}[\s\-]?\d{5}[\s\-]?\d\b'

    # Centrelink CRN pattern.
    # Real CRNs are 9 digits + a letter ("123 456 789A" / "123456789A").
    # The 9-char alphanumeric alternative is kept for older docs that print
    # the CRN without its check letter.
    CRN_PATTERN = r'\b\d{3}[\s\-]?\d{3}[\s\-]?\d{3}[A-Za-z]\b|\b[A-Z0-9]{9}\b'

    # Student ID pattern (3 uppercase letters + digits)
    STUDENT_ID_PATTERN = r'\b[A-Z]{3}\d{3,}\b'

    # Victorian Student Number: nine digits, ONLY after its own label. A bare
    # nine-digit number is never one. The value may sit on the label's line or
    # at the start of the next one (a table or form cell), and may be printed
    # "123 456 789" or "123-456-789". Separators never include a line break
    # ([^\S\n]); one, and one empty line, may lie between label and number.
    VSN_PATTERN = (
        r'(?i)(?<![A-Za-z0-9])'
        r'(?:VSN\.?|V\.S\.N\.?|Victorian\s+Student\s+(?:Number|No(?![A-Za-z])\.?)'
        r'|Student\s*(?:Number|No(?![A-Za-z])\.?|I\.?D(?![A-Za-z])\.?|\#(?!\d)))'
        r'(?![A-Za-z])'
        r'(?:\s*\(\s*V\.?S\.?N\.?\s*\))?'
        r'(?:[^\S\n]*(?:Number(?![A-Za-z])|No(?![A-Za-z])\.?|[#:\-\u2013\u2014=|]))*'
        r'[^\S\n]*(?:\n(?:[^\S\n]*\n)?[^\S\n]*(?:[:\-\u2013\u2014|][^\S\n]*)?)?'
        rf'(?P<vsn>{NINE_DIGITS})'
        r'(?![A-Za-z0-9])(?![,./\-\u2010-\u2015]\d)'
    )
    # The same label as the heading of a column, and what parts two columns.
    _VSN_LABEL = (r'(?:VSNs?|V\.S\.N\.?|(?:Victorian\s+)?Student\s*(?:Numbers?|No\.?|I\.?D\.?s?|\#))'
                  r'(?:\s*\(\s*V\.?S\.?N\.?\s*\))?')
    _COLUMN = re.compile(r'\s*\|\s*|\s*[\t\u2028]\s*|[^\S\n]{2,}')
    # Other headings, for text with one cell to a line, or a scan where a
    # single space is left between columns.
    _HEADING = (r'(?:(?:sur|(?:first|given|last|family|student) )?names?|year(?: level)?|class|form'
                r'|home ?group|d\.?o\.?b\.?|date of birth|born|gender|sex|address|phone|email|school|age'
                r'|teacher|room|notes?|comments?|reference|invoice|score|parents?|guardian)')

    # NDIS participant number (9 digits, requires keyword)
    # Printed as "430 123 456" as often as "430123456".
    NDIS_PATTERN = r'(?i)(?:ndis|participant)\s*(?:number|no\.?|#)?\s*:?\s*(\d{3}[\s\-]?\d{3}[\s\-]?\d{3})\b'

    # Australian Business Number (11 digits, requires keyword)
    ABN_PATTERN = r'(?i)abn\s*:?\s*(\d{2}[\s\-]?\d{3}[\s\-]?\d{3}[\s\-]?\d{3})\b'

    # Passport number (requires keyword)
    # One letter + 7 digits (pre-2003) or two letters + 7 digits (current).
    PASSPORT_PATTERN = r'(?i)passport\s*(?:number|no\.?|#)?\s*:?\s*([A-Z]{1,2}\d{7})\b'

    # DOB label patterns (must precede date)
    # Whole words only: without \b, "Born" fired on "Osborne", "stubborn" and
    # "Dobson", turning every date on that line into a date of birth.
    DOB_LABELS = [
        r'\bDOB\b',
        r'\bD\.O\.B\.?',
        r'\bDate of Birth\b',
        r'\bBorn\b',
        r'\bBirth Date\b',
    ]

    # Month-name fragment shared by the date patterns below
    _MONTHS = (
        r'(?:January|February|March|April|May|June|July|August|September|'
        r'October|November|December|Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)'
    )

    # Date patterns (various formats). Only flagged as DOB when a DOB label
    # is present on the same line (or the line above) — see _detect_dob().
    DATE_PATTERNS = [
        r'\d{1,2}/\d{1,2}/\d{2,4}',   # DD/MM/YYYY and DD/M/YY
        r'\d{1,2}-\d{1,2}-\d{2,4}',   # DD-MM-YYYY
        r'\d{1,2}\.\d{1,2}\.\d{2,4}', # DD.MM.YYYY
        r'\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?' + _MONTHS + r'\s+\d{2,4}',  # 12th (of) March 2015
        _MONTHS + r'\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{2,4}',  # March 12, 2015
    ]

    # Contextual keywords for family member detection
    FAMILY_KEYWORDS = [
        r'Mother',
        r'Father',
        r'Parent',
        r'Guardian',
        r'Mum',
        r'Dad',
        r'Step-mother',
        r'Step-father',
        r'Step-parent',
        r'Carer',
        r'Caregiver',
        r'Emergency Contact',
        r'Next of Kin',
        r'Brother',
        r'Sister',
        r'Sibling',
        r'Partner',
        r'Family member',
        r'Lives with',
        r'Referred by parent',
        r'Parent/Guardian signature',
        r'Stepmother', r'Stepfather', r'Foster\s+parent', r'Foster\s+carer',
        r'Legal\s+guardian', r'Primary\s+carer', r'Kinship\s+carer',
        r'Aunt', r'Uncle', r'Grandparent', r'Grandmother', r'Grandfather',
    ]

    def __init__(self, student_name: str, parent_names: List[str] = None, family_names: List[str] = None, organisation_names: List[str] = None):
        """
        Initialize the PII detector

        Args:
            student_name: Full name of the student
            parent_names: List of parent/guardian names
            family_names: List of other family member names
            organisation_names: List of organisation/school names to detect
        """
        # Names go through the same normalisation as the text they are
        # searched in. A surname pasted from Word carries a curly apostrophe
        # ("O’Brien"); the page text is normalised to "O'Brien" before
        # matching, so an unnormalised name could never be found.
        self.student_name = _normalise_text(student_name).strip()
        self.parent_names = [_normalise_text(n).strip() for n in (parent_names or []) if n and n.strip()]
        self.family_names = [_normalise_text(n).strip() for n in (family_names or []) if n and n.strip()]
        self.organisation_names = [_normalise_text(n).strip() for n in (organisation_names or []) if n and n.strip()]

        # Generate name variations
        self.name_variations = self._generate_name_variations()

    def _generate_name_variations(self) -> List[str]:
        """Generate variations of the student name (first, last, initials, etc.)"""
        main_vars, self._nickname_variations = generate_name_variations(
            self.student_name,
            preserve_short_name=self.student_name,
            include_nicknames=True
        )
        return main_vars

    @staticmethod
    def _peek_next_line(lines: list, line_idx: int) -> str:
        """Return the next line if it exists, else empty string."""
        if line_idx + 1 < len(lines):
            return lines[line_idx + 1]
        return ""

    def detect_pii_in_text(self, text: str, page_num: int) -> List[PIIMatch]:
        """
        Detect all PII in the given text

        Args:
            text: Text to analyze
            page_num: Page number in document

        Returns:
            List of PIIMatch objects
        """
        # Normalise input text (handles smart quotes, ligatures, NFKC decomposition)
        from document_text import for_detection   # which imports this module
        *with_gaps, text = map(_normalise_text, for_detection(text))

        matches = self._detect_in_reading(text, page_num)
        # Again with the unseen characters in, where each one ends a word:
        # without them "Medicare<gap>2123" is one word and matches nothing.
        for reading in with_gaps:
            matches += [replace(m, text=m.text.replace(GAP, ''), context=m.context.replace(GAP, ''))
                        for m in self._detect_in_reading(reading, page_num)]
        return matches

    def _detect_in_reading(self, text: str, page_num: int) -> List[PIIMatch]:
        matches = []

        lines = text.split('\n')
        for line_idx, line in enumerate(lines):
            line_num = line_idx + 1
            # Detect student name and variations
            matches.extend(self._detect_names(line, page_num, line_num))

            # Detect phone numbers
            matches.extend(self._detect_phones(line, page_num, line_num))

            # Detect emails
            matches.extend(self._detect_emails(line, page_num, line_num))

            # Detect addresses
            matches.extend(self._detect_addresses(line, page_num, line_num, lines, line_idx))

            # Detect Medicare numbers
            matches.extend(self._detect_medicare(line, page_num, line_num, lines, line_idx))

            # Detect CRN
            matches.extend(self._detect_crn(line, page_num, line_num, lines, line_idx))

            # Detect student IDs
            matches.extend(self._detect_student_id(line, page_num, line_num))

            # Detect DOB (context-sensitive)
            matches.extend(self._detect_dob(line, page_num, line_num, lines, line_idx))

            # Detect contextual family names
            matches.extend(self._detect_contextual_names(line, page_num, line_num, lines, line_idx))

            # Detect a name by the title in front of it
            known = {m.text for m in matches if m.line_num == line_num}
            for match in self._detect_titled_names(line, page_num, line_num):
                if match.text not in known:
                    known.add(match.text)
                    matches.append(match)

            # Detect organisation names
            matches.extend(self._detect_organisation_names(line, page_num, line_num))

            # Detect NDIS, ABN, passport numbers
            matches.extend(self._detect_ndis(line, page_num, line_num, lines, line_idx))
            matches.extend(self._detect_abn(line, page_num, line_num, lines, line_idx))
            matches.extend(self._detect_passport(line, page_num, line_num, lines, line_idx))

        # Whole text, not line by line: a name can be cut at a line end, and
        # the label and number can be split.
        matches.extend(self._detect_cut_names(text, page_num))
        matches.extend(self._detect_cut_details(text, page_num))
        matches.extend(self._detect_student_number(text, lines, page_num))

        return matches

    def _detect_names(self, line: str, page_num: int, line_num: int) -> List[PIIMatch]:
        """Detect student name variations"""
        matches = []
        for variation in self.name_variations:
            for start, end, found in name_hits(variation, line):
                context = self._get_context(line, start, end)
                matches.append(PIIMatch(
                    text=found,
                    category='Student name',
                    confidence=0.95,
                    page_num=page_num,
                    line_num=line_num,
                    context=context
                ))

        # Nickname variations at lower confidence. Same case rule as every
        # other name (match_flags): "Ed" for Edward is not "ED" or "ed".
        for nick in getattr(self, '_nickname_variations', []):
            for start, end, found in name_hits(nick, line):
                matches.append(PIIMatch(
                    text=found, category="Student name (nickname)", confidence=0.75,
                    page_num=page_num, line_num=line_num,
                    context=self._get_context(line, start, end)
                ))
        return matches

    def _detect_cut_names(self, text: str, page_num: int) -> List[PIIMatch]:
        """The entered names again, where one runs over a line end or has something unseen in or beside it."""
        entered = [(self.name_variations, 'Student name', 0.95),
                   (self._nickname_variations, 'Student name (nickname)', 0.75)]
        entered += [(self._entered_name_variations(n), 'Parent/Guardian (user-provided)', 0.95)
                    for n in self.parent_names]
        entered += [(self._entered_name_variations(n), 'Family member (user-provided)', 0.95)
                    for n in self.family_names]
        entered += [(self._organisation_variations(n), 'Organisation name', 0.95)
                    for n in self.organisation_names]
        return [
            PIIMatch(text=found, category=category, confidence=confidence,
                     page_num=page_num, line_num=text.count('\n', 0, start) + 1,
                     context=self._get_context(text, start, end).replace('\n', ' '))
            for names, category, confidence in entered for name in names
            for start, end, found in name_hits(name, text)
            if '\n' in text[start:end] or GAP in text[max(0, start - 1):end + 1]]

    def _detect_cut_details(self, text: str, page_num: int) -> List[PIIMatch]:
        """Email addresses, phone numbers and addresses that run over a line end."""
        found = []   # category, start, end, the text to offer
        for at in re.finditer('@', text):
            first = max(0, at.start() - 90)
            before = self._EMAIL_BEFORE.search(text, first, at.start())
            after = self._EMAIL_AFTER.match(text, at.end(), at.end() + 120)
            if before and after:
                hit = text[before.start():after.end()]
                if re.search(r'\s', hit) and (
                        self._EMAIL_END.search(hit) or not re.search(r'\s@|@[^\S\n]+\S', hit)):
                    found.append(('Email address', before.start(), after.end(), re.sub(r'\s', '', hit)))
        for pattern in self.PHONE_PATTERNS:
            for hit in re.finditer(rf'(?<![\d.])(?:{pattern})(?!\d)', text):
                head, _, rest = hit.group().partition('\n')
                if not rest or '\n' in rest:
                    continue
                # Not numbers: "Term 02" above "2023 2024", a date or a term
                # that ends in its year, and rows of figures.
                if head[0] in '+(' or (
                        sum(c.isdigit() for c in head) >= 4
                        and (not re.search(r'(?<!\d)(?:19|20)\d\d\s*$', head)
                             or re.search(r'\b(?:phone|ph|tel|telephone|mobile|mob|fax|call|ring|home|work|contact)\b[:.\s]*$',
                                          text[max(0, hit.start() - 20):hit.start()], re.I))
                        and not (re.fullmatch(r'\d\d \d{4}\s*', head)
                                 and re.match(r'[^\S\n]+(?!0)\d{4}\b', text[hit.end():hit.end() + 12]))):
                    found.append(('Phone number', *hit.span(), re.sub(r'\s+', ' ', hit.group())))
        for hit in self._CUT_ADDRESS.finditer(text):
            if 1 <= hit.group().count('\n') <= 2 and not self._HEADINGS.search(hit.group()):
                found.append(('Address', *hit.span(), re.sub(r'\s+', ' ', hit.group())))
        return [
            PIIMatch(text=offered, category=category, confidence=0.95, page_num=page_num,
                     line_num=text.count('\n', 0, start) + 1,
                     context=self._get_context(text, start, end).replace('\n', ' '))
            for category, start, end, offered in found]

    def _detect_phones(self, line: str, page_num: int, line_num: int) -> List[PIIMatch]:
        """Detect Australian phone numbers"""
        matches = []
        for pattern_str in self.PHONE_PATTERNS:
            pattern = re.compile(pattern_str)
            for match in pattern.finditer(line):
                context = self._get_context(line, match.start(), match.end())
                matches.append(PIIMatch(
                    text=match.group(),
                    category='Phone number',
                    confidence=0.95,
                    page_num=page_num,
                    line_num=line_num,
                    context=context
                ))
        return matches

    def _detect_emails(self, line: str, page_num: int, line_num: int) -> List[PIIMatch]:
        """Detect email addresses"""
        matches = []
        pattern = re.compile(self.EMAIL_PATTERN)
        for match in pattern.finditer(line):
            context = self._get_context(line, match.start(), match.end())
            matches.append(PIIMatch(
                text=match.group(),
                category='Email address',
                confidence=0.95,
                page_num=page_num,
                line_num=line_num,
                context=context
            ))
        return matches

    def _detect_addresses(self, line: str, page_num: int, line_num: int, lines=None, line_idx=None) -> List[PIIMatch]:
        """Detect Australian addresses — full (state+postcode) and street-only."""
        matches = []
        full_spans = []
        pattern = re.compile(self.ADDRESS_PATTERN, re.IGNORECASE)
        for match in pattern.finditer(line):
            full_spans.append((match.start(), match.end()))
            context = self._get_context(line, match.start(), match.end())
            matches.append(PIIMatch(
                text=match.group(),
                category='Address',
                confidence=0.95,
                page_num=page_num,
                line_num=line_num,
                context=context
            ))

        # Street-only fallback (no state/postcode) — medium confidence.
        # NOT case-insensitive: street names must be capitalised.
        street_pattern = re.compile(self.STREET_ONLY_PATTERN)
        for match in street_pattern.finditer(line):
            if any(match.start() >= s and match.end() <= e for s, e in full_spans):
                continue  # Already covered by a full address match
            context = self._get_context(line, match.start(), match.end())
            matches.append(PIIMatch(
                text=match.group(),
                category='Address',
                confidence=0.65,
                page_num=page_num,
                line_num=line_num,
                context=context
            ))
        return matches

    def _detect_medicare(self, line: str, page_num: int, line_num: int, lines=None, line_idx=None) -> List[PIIMatch]:
        """Detect Medicare numbers"""
        matches = []
        if 'medicare' not in line.lower():
            return matches
        pattern = re.compile(self.MEDICARE_PATTERN)
        for match in pattern.finditer(line):
            context = self._get_context(line, match.start(), match.end())
            matches.append(PIIMatch(
                text=match.group(),
                category='Medicare number',
                confidence=0.95,
                page_num=page_num,
                line_num=line_num,
                context=context
            ))
        # Cross-line: keyword found but no number on this line
        if not matches and lines is not None and line_idx is not None:
            next_line = self._peek_next_line(lines, line_idx)
            if next_line:
                for m in re.finditer(self.MEDICARE_PATTERN, next_line):
                    matches.append(PIIMatch(
                        text=m.group(), category="Medicare number", confidence=0.90,
                        page_num=page_num, line_num=line_num + 1,
                        context=self._get_context(next_line, m.start(), m.end())
                    ))
        return matches

    def _detect_crn(self, line: str, page_num: int, line_num: int, lines=None, line_idx=None) -> List[PIIMatch]:
        """Detect Centrelink CRN"""
        matches = []
        has_keyword = 'CRN' in line.upper()
        if has_keyword:
            pattern = re.compile(self.CRN_PATTERN)
            for match in pattern.finditer(line):
                context = self._get_context(line, match.start(), match.end())
                matches.append(PIIMatch(
                    text=match.group(),
                    category='Centrelink CRN',
                    confidence=0.65,
                    page_num=page_num,
                    line_num=line_num,
                    context=context
                ))
            # Cross-line: keyword found but no CRN token on this line
            if not matches and lines is not None and line_idx is not None:
                next_line = self._peek_next_line(lines, line_idx)
                if next_line:
                    for m in re.finditer(self.CRN_PATTERN, next_line):
                        matches.append(PIIMatch(
                            text=m.group(), category="Centrelink CRN", confidence=0.60,
                            page_num=page_num, line_num=line_num + 1,
                            context=self._get_context(next_line, m.start(), m.end())
                        ))
        return matches

    def _detect_student_id(self, line: str, page_num: int, line_num: int) -> List[PIIMatch]:
        """Detect student ID (3 letters + digits)"""
        matches = []
        pattern = re.compile(self.STUDENT_ID_PATTERN)
        for match in pattern.finditer(line):
            # Check if first 3 letters match student surname
            id_text = match.group()
            surname_prefix = self.student_name.split()[-1][:3].upper() if ' ' in self.student_name else self.student_name[:3].upper()

            confidence = 0.95 if id_text[:3] == surname_prefix else 0.65
            context = self._get_context(line, match.start(), match.end())
            matches.append(PIIMatch(
                text=match.group(),
                category='Student ID',
                confidence=confidence,
                page_num=page_num,
                line_num=line_num,
                context=context
            ))
        return matches

    def _detect_student_number(self, text: str, lines: list, page_num: int) -> List[PIIMatch]:
        """Detect Victorian Student Numbers: after their label (VSN_PATTERN),
        and anywhere on the page below a heading for them."""
        found = set()   # (line index, start, end)
        for m in re.finditer(self.VSN_PATTERN, text):
            start = m.start('vsn')
            line_idx = text.count('\n', 0, start)
            column = start - (text.rfind('\n', 0, start) + 1)
            line = lines[line_idx]
            end = max((e for s, e in self._nine_digit_runs(line) if s <= column < e),
                      default=column + len(m.group('vsn')))
            # "123 456 789 0" is a longer number, not a VSN and a stray digit.
            # A date or time in the next column does not count.
            # Nor does "10 years", which a scan leaves one space away.
            if not line[column:end].isdigit() and re.match(
                    r'[^\S\n]\d+(?![\d/.\-:]|[^\S\n]+[A-Za-z])', line[end:]):
                continue
            found.add((line_idx, column, end))
        heading = next((i for i, line in enumerate(lines) if self._is_student_number_heading(lines, i)), None)
        if heading is not None:
            # No guess at where the table ends: an extra one can be unticked
            # on the review screen, but one missed cannot be seen there.
            found |= {(i, *run) for i in range(heading, len(lines)) for run in self._nine_digit_runs(lines[i])}
        return [PIIMatch(
            text=lines[i][start:end], category='Student number', confidence=0.95,
            page_num=page_num, line_num=i + 1, context=self._get_context(lines[i], start, end),
        ) for i, start, end in sorted(found)]

    @staticmethod
    def _nine_digit_runs(line: str) -> List[Tuple[int, int]]:
        """
        Where a line holds something shaped like a student number. Readings
        that share digits, as in "100 234 567 891", are given as one span, so
        no digit is left behind, and also one by one, so the number is found where it stands alone elsewhere.
        """
        groups: List[List[Tuple[int, int]]] = []
        for m in re.finditer(
                rf'(?<![A-Za-z0-9])(?<!\d[,./])(?<!\+61[^\S\n])(?=({NINE_DIGITS})(?![A-Za-z0-9])(?![,./]\d))', line):
            if groups and m.start(1) < groups[-1][-1][1]:
                groups[-1].append(m.span(1))
            else:
                groups.append([m.span(1)])

        def whole(start, end):
            """A hyphen and more digits make it part of a longer number."""
            return not (re.search(r'\d[\-\u2010-\u2015]$', line[:start])
                        or re.match(r'[\-\u2010-\u2015]\d', line[end:]))

        found = set()
        for group in groups:
            if not whole(group[0][0], group[-1][1]):
                group = [reading for reading in group if whole(*reading)]
            found.update(group)
            start = 0
            for i in range(1, len(group) + 1):
                if i == len(group) or group[i][0] >= group[i - 1][1]:
                    found.add((group[start][0], group[i - 1][1]))
                    start = i
        return sorted(found)

    def _is_student_number_heading(self, lines: list, at: int) -> bool:
        """Whether a line heads a column of student numbers. Prose that only
        mentions them does not."""
        known = rf'(?:{self._HEADING}|{self._VSN_LABEL})'

        def could_be_headings(text):
            """No digits, and every word with a capital or a known heading."""
            words = re.findall(r'[^\W\d_]+', re.sub(
                rf'(?<!\w){known}(?!\w)', 'X', text, flags=re.IGNORECASE))
            return not re.search(r'\d', text) and bool(words) and all(w[0].isupper() for w in words)

        line = lines[at]
        if not re.search(rf'(?<!\w){self._VSN_LABEL}(?!\w)', line, re.IGNORECASE):
            return False
        alone = [bool(re.fullmatch(rf'{self._VSN_LABEL}\s*:?', c.strip(' |'), re.IGNORECASE))
                 for c in self._COLUMN.split(line.strip())]
        if any(alone) and len(alone) == 1:
            # One cell to a line: a heading if there is another beside it.
            before = next((other for other in reversed(lines[:at]) if other.strip()), '')
            after = next((other for other in lines[at + 1:] if other.strip()), '')
            return could_be_headings(before) or could_be_headings(after)
        return any(alone) or could_be_headings(line)

    def _detect_dob(self, line: str, page_num: int, line_num: int, lines=None, line_idx=None) -> List[PIIMatch]:
        """Detect date of birth (only when preceded by label)"""
        matches = []

        # Check if line contains DOB label
        has_dob_label = any(re.search(label, line, re.IGNORECASE) for label in self.DOB_LABELS)

        if has_dob_label:
            # Look for dates in this line
            for date_pattern in self.DATE_PATTERNS:
                pattern = re.compile(date_pattern)
                for match in pattern.finditer(line):
                    context = self._get_context(line, match.start(), match.end())
                    matches.append(PIIMatch(
                        text=match.group(),
                        category='Date of birth',
                        confidence=0.95,
                        page_num=page_num,
                        line_num=line_num,
                        context=context
                    ))

            # Cross-line: label found but no date on this line — peek at next line
            if not matches and lines is not None and line_idx is not None:
                next_line = self._peek_next_line(lines, line_idx)
                if next_line:
                    for date_pattern in self.DATE_PATTERNS:
                        for m in re.finditer(date_pattern, next_line):
                            matches.append(PIIMatch(
                                text=m.group(), category="Date of birth", confidence=0.90,
                                page_num=page_num, line_num=line_num + 1,
                                context=self._get_context(next_line, m.start(), m.end())
                            ))
        return matches

    def _value_in_next_cell(self, pattern: str, category: str, confidence: float,
                            page_num: int, line_num: int, lines, line_idx) -> List[PIIMatch]:
        """
        A label that ends its line and a number that starts the next, or the
        one after a single empty line: two cells of a table.
        """
        if lines is None or line_idx is None:
            return []
        line = lines[line_idx]
        below = line_idx + 1
        if below < len(lines) and not lines[below].strip():
            below += 1
        if below >= len(lines):
            return []
        for m in re.finditer(pattern, f"{line}\n{lines[below]}"):
            if m.start() < len(line) < m.start(1):
                start = m.start(1) - len(line) - 1
                return [PIIMatch(
                    text=m.group(1), category=category, confidence=confidence,
                    page_num=page_num, line_num=line_num + below - line_idx,
                    context=self._get_context(lines[below], start, start + len(m.group(1))))]
        return []

    def _detect_ndis(self, line: str, page_num: int, line_num: int, lines=None, line_idx=None) -> List[PIIMatch]:
        """Detect NDIS participant numbers (9 digits with keyword)."""
        matches = []
        for m in re.finditer(self.NDIS_PATTERN, line):
            matches.append(PIIMatch(
                text=m.group(1), category="NDIS number", confidence=0.90,
                page_num=page_num, line_num=line_num,
                context=self._get_context(line, m.start(), m.end())
            ))
        return matches or self._value_in_next_cell(
            self.NDIS_PATTERN, "NDIS number", 0.90, page_num, line_num, lines, line_idx)

    def _detect_abn(self, line: str, page_num: int, line_num: int, lines=None, line_idx=None) -> List[PIIMatch]:
        """Detect Australian Business Numbers (11 digits with keyword)."""
        matches = []
        for m in re.finditer(self.ABN_PATTERN, line):
            matches.append(PIIMatch(
                text=m.group(1), category="ABN", confidence=0.90,
                page_num=page_num, line_num=line_num,
                context=self._get_context(line, m.start(), m.end())
            ))
        return matches or self._value_in_next_cell(
            self.ABN_PATTERN, "ABN", 0.90, page_num, line_num, lines, line_idx)

    def _detect_passport(self, line: str, page_num: int, line_num: int, lines=None, line_idx=None) -> List[PIIMatch]:
        """Detect passport numbers (letter + 7 digits with keyword)."""
        matches = []
        for m in re.finditer(self.PASSPORT_PATTERN, line):
            matches.append(PIIMatch(
                text=m.group(1), category="Passport number", confidence=0.65,
                page_num=page_num, line_num=line_num,
                context=self._get_context(line, m.start(), m.end())
            ))
        return matches or self._value_in_next_cell(
            self.PASSPORT_PATTERN, "Passport number", 0.65, page_num, line_num, lines, line_idx)

    def _detect_contextual_names(self, line: str, page_num: int, line_num: int, lines=None, line_idx=None) -> List[PIIMatch]:
        """Detect names appearing after contextual keywords"""
        matches = []

        # Check for family keywords
        for keyword in self.FAMILY_KEYWORDS:
            category = 'Parent/Guardian' if any(k in keyword.lower() for k in ['mother', 'father', 'parent', 'mum', 'dad', 'guardian', 'carer', 'partner']) else 'Family member'

            # Name capture pattern: 1-2 capitalised words (or ALL-CAPS words)
            _name_pat = r'([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?|[A-Z]{2,}(?:\s+[A-Z]{2,})?)'

            # Three syntactic patterns for how documents reference family members:
            #   1. "Father: Nick" or "Father Nick"  (colon/space)
            #   2. "his father (Nick)"               (parenthetical)
            #   3. "his sister, Summer,"              (comma-separated)
            # Keyword matching is case-insensitive via a scoped inline flag,
            # but the name capture stays case-SENSITIVE — a global IGNORECASE
            # silently defeated the [A-Z][a-z]+ capitalisation requirement and
            # flagged words like "email" in "Parent email:" as names.
            patterns = [
                re.compile(r'\b(?i:' + keyword + r')[:\s]+' + _name_pat),
                re.compile(r'\b(?i:' + keyword + r')\s*\(\s*' + _name_pat + r'\s*\)'),
                re.compile(r'\b(?i:' + keyword + r'),\s+' + _name_pat),
            ]

            found_name = False
            for pattern in patterns:
                for match in pattern.finditer(line):
                    name = match.group(1)
                    # Skip common words, articles, prepositions, and professional titles
                    if name.lower() not in _CONTEXTUAL_NAME_EXCLUDE and not _is_event_phrase(name):
                        found_name = True
                        context = self._get_context(line, match.start(1), match.end(1))
                        matches.append(PIIMatch(
                            text=name,
                            category=category,
                            confidence=0.65,
                            page_num=page_num,
                            line_num=line_num,
                            context=context
                        ))

            # Cross-line: keyword matched but no name captured on this line
            if not found_name and lines is not None and line_idx is not None:
                keyword_pat = re.compile(r'\b' + keyword + r'\b', re.IGNORECASE)
                if keyword_pat.search(line):
                    next_line = self._peek_next_line(lines, line_idx)
                    if next_line:
                        name_only = re.compile(r'^' + _name_pat)
                        m = name_only.match(next_line.strip())
                        if (m and m.group(1).lower() not in _CONTEXTUAL_NAME_EXCLUDE
                                and not _is_event_phrase(m.group(1))):
                            matches.append(PIIMatch(
                                text=m.group(1), category=category,
                                confidence=0.60, page_num=page_num,
                                line_num=line_num + 1,
                                context=next_line.strip()[:80]
                            ))

        # Also check user-provided parent/family names. Like the student, a
        # parent is written by first name alone ("Marcus said…") far more often
        # than in full, and a title typed into the box ("Mr John Bob") must not
        # stop "John Bob" from being found — so the same variations apply.
        for parent_name in self.parent_names:
            variations = self._entered_name_variations(parent_name)
            for variation in variations:
                for start, end, found in name_hits(variation, line):
                    context = self._get_context(line, start, end)
                    matches.append(PIIMatch(
                        text=found,
                        category='Parent/Guardian (user-provided)',
                        confidence=0.95,
                        page_num=page_num,
                        line_num=line_num,
                        context=context
                    ))

        for family_name in self.family_names:
            variations = self._entered_name_variations(family_name)
            for variation in variations:
                for start, end, found in name_hits(variation, line):
                    context = self._get_context(line, start, end)
                    matches.append(PIIMatch(
                        text=found,
                        category='Family member (user-provided)',
                        confidence=0.95,
                        page_num=page_num,
                        line_num=line_num,
                        context=context
                    ))

        return matches

    def _detect_titled_names(self, line: str, page_num: int, line_num: int) -> List[PIIMatch]:
        """
        Offer the word after a title as a name, down to two letters.

        The language model often does not tag "Mr Vo", and the orchestrator
        drops its hits under three letters, so such a surname was offered only
        if somebody had typed it in. A wrong guess ("Dr No") can be unticked.
        """
        matches = []
        for hit in _TITLED_NAME.finditer(line):
            title, name = hit.group('title'), hit.group('name')
            word = name.lower()
            if len(name) < MIN_NAME_LENGTH or not name[0].isupper() or word in _NOT_AFTER_TITLE:
                continue
            if title.lower() == 'miss' and word in _NOT_AFTER_MISS:
                continue
            if title.lower() == 'prof' and word in _NOT_AFTER_PROF:
                continue
            if title == 'MS' and not name.isupper():
                continue   # MS Word, MS Teams
            if title.lower() == 'dr' and _STREET_BEFORE.search(line[:hit.start()]):
                continue
            offered, last = [name], hit.group('last') or ''
            if (len(last) >= MIN_NAME_LENGTH and last[0].isupper()
                    and last.lower() not in COMMON_WORDS and last.lower() not in _NOT_AFTER_TITLE):
                offered += [name + hit.group('gap') + last, last]
            for text in offered:
                matches.append(PIIMatch(
                    text=text,
                    category='Person name (after a title)',
                    confidence=0.65,
                    page_num=page_num,
                    line_num=line_num,
                    context=self._get_context(line, hit.start('name'), hit.end('name')),
                ))
        return matches

    @staticmethod
    def _entered_name_variations(name: str) -> List[str]:
        """
        Variations of a user-entered parent/family name. The typed string is
        always kept; single-word variations that are relationship words or
        articles are not — "The Smith family" or "Nan Jean" in the box must not
        flag every "the" or "nan" in the document.
        """
        name = name.strip()
        if not name:
            return []
        core = ' '.join(t for t in name.split()
                        if t.lower().strip(',') not in _ENTERED_NAME_STOPWORDS) or name
        variations, _ = generate_name_variations(core, include_nicknames=False)
        out = [name] + [
            v for v in variations
            if not all(t.lower() in _ENTERED_NAME_STOPWORDS for t in v.split())
        ]
        return list(dict.fromkeys(out))

    @staticmethod
    def _organisation_variations(org_name: str) -> List[str]:
        """The full name, and each word of it that is not a common or generic one."""
        # Generic words that should NOT become standalone variations
        generic = {
            'school', 'primary', 'secondary', 'college', 'clinic',
            'centre', 'center', 'hospital', 'practice', 'academy',
            'institute', 'university', 'department', 'service',
            'services', 'psychology', 'medical', 'health', 'group',
            'the', 'and', 'for', 'inc', 'ltd', 'pty',
        }
        words = (w.strip("''\u2019") for w in org_name.split())
        return [org_name] + [w for w in words if len(w) >= 3
                             and w.lower() not in _CONTEXTUAL_NAME_EXCLUDE
                             and w.lower() not in generic]

    def _detect_organisation_names(self, line: str, page_num: int, line_num: int) -> List[PIIMatch]:
        """Detect user-provided organisation names and their significant words."""
        matches = []

        for org_name in self.organisation_names:
            for name in self._organisation_variations(org_name):
                for start, end, found in name_hits(name, line):
                    matches.append(PIIMatch(
                        text=found,
                        category='Organisation name',
                        confidence=0.95,
                        page_num=page_num,
                        line_num=line_num,
                        context=self._get_context(line, start, end),
                        source='regex',
                    ))

        return matches

    def _get_context(self, line: str, start: int, end: int, context_chars: int = 50) -> str:
        """Get surrounding context for a match"""
        # Get text before and after the match
        before = line[max(0, start - context_chars):start]
        matched = line[start:end]
        after = line[end:min(len(line), end + context_chars)]

        # Clean up and format
        context = f"...{before}**{matched}**{after}..."
        return context.strip()
