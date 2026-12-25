"""
Pseudonym Map
Builds privacy-safe replacement labels for de-identification mode.

The governing rule: a label must never carry information derived from the real
name. "Billy Bob" becomes [Student], never [Student(BB)] — initials are barely
pseudonymous in a small school community. Labels are role + sequence number
only, and the real names live solely in the run's key file.
"""

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

from document_text import name_text
from pii_detector import generate_name_variations
from redactor import _pii_visible_in_text
from role_labels import (
    has_unknown_word, holds_initials, holds_name_part, is_job_title)


# Structured PII maps straight to a generic token: once the value is gone there
# is no identity left to number.
CATEGORY_LABELS = {
    'Phone number': '[phone]',
    'Email address': '[email]',
    'Address': '[address]',
    'Date of birth': '[date of birth]',
    'Medicare number': '[Medicare number]',
    'Student ID': '[student ID]',
    'Student number': '[student number]',
    'Centrelink CRN': '[Centrelink CRN]',
    'NDIS number': '[NDIS number]',
    'ABN': '[ABN]',
    'Passport number': '[passport number]',
    'Location (NER)': '[location]',
    'Date/Time (NER)': '[date]',
}

STUDENT_LABEL = '[Student]'
SHARED_SURNAME_LABEL = '[Family name]'

# Role -> label stem. The user confirms a role per discovered person; the tool
# proposes but never assumes, because a wrong role (a paediatrician labelled
# [Teacher]) makes an AI misread clinical advice as classroom observation.
ROLE_LABELS = {
    'student': 'Student',          # internal — the subject is never classified
    'organisation': 'Organisation',
    'parent': 'Parent',
    'carer': 'Carer',
    'family_member': 'Family member',
    'teacher': 'Teacher',
    'school_staff': 'School staff',
    'health': 'Health professional',
    'support_worker': 'Support worker',
    'other_student': 'Other student',
    'other': 'Other person',
}

# Offered in the UI dropdown, in this order.
ASSIGNABLE_ROLES = [
    'parent', 'carer', 'family_member', 'teacher', 'school_staff',
    'health', 'support_worker', 'other_student', 'other',
]

DEFAULT_ROLE = 'other'
MAX_CUSTOM_ROLE_LEN = 30
FALLBACK_NAME_LABEL = '[name]'
FALLBACK_LABEL = '[redacted]'

# Owner priority. When a given name is shared by several people, the bare first
# name resolves to the highest-priority claimant — a lone first name in a school
# report overwhelmingly means the subject student. A discovered person outranks
# an organisation: "Smith Family Practice" plus "Dr Jane Smith" must leave the
# bare "Smith" as the doctor, not turn it into [Organisation].
_PRIORITY_STUDENT = 0
_PRIORITY_PARENT = 1
_PRIORITY_FAMILY = 2
_PRIORITY_PERSON = 3
_PRIORITY_ORG = 4

# Words that must not become standalone organisation variations. Mirrors the
# generic-word filter in PIIDetector._detect_organisation_names.
_ORG_GENERIC_WORDS = {
    'school', 'primary', 'secondary', 'college', 'clinic',
    'centre', 'center', 'hospital', 'practice', 'academy',
    'institute', 'university', 'department', 'service',
    'services', 'psychology', 'medical', 'health', 'group',
    'the', 'and', 'for', 'inc', 'ltd', 'pty',
}

_POSSESSIVE_RE = re.compile(r"['’]s$")

_HONORIFICS = {'mr', 'mrs', 'ms', 'miss', 'mx', 'dr', 'doctor',
               'prof', 'professor', 'sir', 'madam'}

# Words that mean a candidate is a form label or a run-together extraction span,
# not a person. Chosen to avoid plausible Australian surnames.
_NOT_A_PERSON_TOKEN = {
    'email', 'phone', 'mobile', 'telephone', 'address', 'date', 'birth', 'dob',
    'medicare', 'crn', 'ndis', 'abn', 'passport', 'number', 'details',
    'signature', 'contact', 'guardian', 'parent', 'student', 'teacher',
    'school', 'report', 'term', 'information', 'assessment',
}


def _norm(text: str) -> str:
    """Casefold and collapse whitespace so variations compare reliably."""
    return ' '.join(name_text(str(text)).lower().split())


def clean_person_name(raw: str):
    """
    Normalise a candidate person name, or return None if it isn't one.

    PDF text extraction routinely hands NER a run-together span like
    "Billy Bob        Date of Birth", and form labels like "Email" get picked up
    as names. Registering those as people invents bogus [Person N] entries and —
    worse — makes the same child two different labels on two different lines.

    Leading honorifics are stripped so "Ms Williams" resolves to the same person
    as "Sarah Williams" rather than becoming a second teacher.
    """
    tokens = name_text(raw or '').split()
    while tokens and tokens[0].lower().rstrip('.') in _HONORIFICS:
        tokens = tokens[1:]
    # NER hands over possessive and sentence-final spans ("Billy Bob's",
    # "Sarah Williams."). Registered as written they minted a phantom
    # [Other person] for a person already known — the student included.
    if tokens:
        last = _POSSESSIVE_RE.sub('', tokens[-1])
        # Keep the full stop on an initial ("Sarah W.") — it is part of the
        # written form the variations are keyed on.
        if len(last.rstrip('.,;:')) >= 2:
            last = last.rstrip('.,;:')
        tokens[-1] = last
        if not tokens[-1]:
            tokens = tokens[:-1]
    if not tokens or len(tokens) > 4:
        return None
    # A lone initial ("P.") is not a person.
    if len(tokens) == 1 and len(tokens[0].strip(".'’-")) < 2:
        return None
    for token in tokens:
        core = token.strip(".'’-")
        if not core:
            return None
        if not core.replace("'", '').replace('’', '').replace('-', '').isalpha():
            return None
        if core.lower() in _NOT_A_PERSON_TOKEN:
            return None
    return ' '.join(tokens)


def _is_form_label(text: str) -> bool:
    """
    Whether `text` is made entirely of document form-label words ("Phone",
    "Email", "Signature") rather than anything that could be a person.

    Cross-line contextual detection flags the capitalised word on the line after
    a "Parent/Guardian:" label as a possible name, so an Australian school
    form's "Phone:" row is routinely offered as PII at medium confidence — and
    it is ticked by default. Blacking it out in redact mode costs nothing; in
    de-identify mode it rewrote the row to "[name]: [phone]", which reads as
    though someone were called Phone.

    Deliberately narrow: only the already-curated _NOT_A_PERSON_TOKEN words, and
    only when EVERY token is one. That set was chosen to exclude plausible
    Australian names, so this can never swallow a real one.
    """
    tokens = (text or '').replace(':', ' ').split()
    if not tokens:
        return False
    return all(t.strip(".,:;'’-").lower() in _NOT_A_PERSON_TOKEN for t in tokens)


def _name_fullness(name: str):
    """
    How complete a written form of a name is, for choosing the one to show in
    the key file. More words wins; ties go to whichever spells more of them out,
    so "Sarah Williams" beats "S. Williams".
    """
    tokens = name.split()
    spelled_out = sum(1 for t in tokens if len(t.strip(".'’-")) > 1)
    return (len(tokens), spelled_out)


def _contains_phrase(tokens, phrase_tokens) -> bool:
    """Whether phrase_tokens appears as a whole-word run inside tokens."""
    n = len(phrase_tokens)
    if not n or n > len(tokens):
        return False
    return any(tokens[i:i + n] == phrase_tokens for i in range(len(tokens) - n + 1))


def is_person_category(category: str) -> bool:
    """
    Whether a PII category describes a person (as opposed to an organisation or
    a structured value). Used to decide which matches get registered as people.

    Deliberately a heuristic over exact strings: detection categories are added
    over time, and a new person category defaulting to 'person' is the safe
    failure mode.
    """
    cl = (category or '').lower()
    if 'organisation' in cl or 'organization' in cl:
        return False
    return any(hint in cl for hint in ('name', 'person', 'parent', 'family'))


class IgnoredPeople:
    """
    The names marked "Not a person" on the "Who's who?" screen. NER offers
    "Anna Baker", "Anna" and "Baker" as three rows and the screen shows one
    person, so ignoring that person covers every written form of the name.
    """

    def __init__(self, names: Optional[List[str]]):
        # For the label check: a job marked "not a person" names nobody.
        self.names = [n for n in names or [] if n and not is_job_title(n)]
        self._forms: Set[str] = set()
        self._phrases: List[List[str]] = []
        for name in names or []:
            name = name_text(name)
            cleaned = clean_person_name(name) or name
            variations, _ = generate_name_variations(cleaned, include_nicknames=False)
            self._forms |= {_norm(f) for f in [name, cleaned, *variations, *cleaned.split()]}
            if len(cleaned.split()) >= 2:
                self._phrases.append(_norm(cleaned).split())
        self._forms.discard('')

    def __contains__(self, text: str) -> bool:
        key = _norm(clean_person_name(text) or text or '')
        return (key in self._forms or _norm(text or '') in self._forms
                or any(_contains_phrase(key.split(), p) for p in self._phrases))


@dataclass
class _Owner:
    """A real person or organisation and the label standing in for them."""
    full_name: str
    priority: int
    seq: int
    role: str = DEFAULT_ROLE
    custom_label: Optional[str] = None
    is_org: bool = False
    variations: Set[str] = field(default_factory=set)
    surname: Optional[str] = None
    # Derived by _assign_role_labels(); never set directly.
    label: str = ''

    @property
    def stem(self) -> str:
        """The bracket text before any number is added."""
        return self.custom_label or ROLE_LABELS.get(self.role, ROLE_LABELS[DEFAULT_ROLE])


@dataclass
class PersonInfo:
    """One discovered person, for the classification screen. Response-only —
    it carries a real name and must never be written to disk."""
    full_name: str
    label: str
    role: str
    custom_label: Optional[str]
    source: str


class PseudonymMap:
    """
    Maps every known name variation to a non-identifying label.

    Two names are the same person only when their full names match or one is a
    recognised short form of the other. Sharing a single token is NOT identity:
    classmate "Billy Chen" must not be absorbed into student "Billy Bob" just
    because they share a first name, or the AI reading the output would
    attribute one child's behaviour to the other.
    """

    def __init__(
        self,
        student_name: str = '',
        parent_names: List[str] = None,
        family_names: List[str] = None,
        organisation_names: List[str] = None,
    ):
        self._owners: List[_Owner] = []
        self._seq = 0
        # variation (normalised) -> [(owner_index, kind)], kind in {'surname','other'}
        self._claims: Dict[str, List[Tuple[int, str]]] = {}
        self._variation_labels: Dict[str, str] = {}
        # Set by the service. See label_for().
        self.ignored = IgnoredPeople([])

        if student_name and student_name.strip():
            self._add_person(name_text(student_name).strip(), 'student', _PRIORITY_STUDENT,
                             include_nicknames=True)

        # Which box the user typed a name into is itself a role statement, so
        # these start classified. They stay editable on the review screen.
        for name in self._clean(parent_names):
            self._add_person(name, 'parent', _PRIORITY_PARENT)

        for name in self._clean(family_names):
            self._add_person(name, 'family_member', _PRIORITY_FAMILY)

        for name in self._clean(organisation_names):
            self._add_org(name)

        self._rebuild()

    # ── Construction ─────────────────────────────────────────────────────

    @staticmethod
    def _clean(names: Optional[List[str]]) -> List[str]:
        cleaned = (name_text(n or '').strip() for n in (names or []))
        return [n for n in cleaned if n]

    def _add_person(self, full_name: str, role: str, priority: int,
                    include_nicknames: bool = False) -> _Owner:
        variations, nicknames = generate_name_variations(
            full_name, include_nicknames=include_nicknames
        )
        parts = full_name.split()
        surname = _norm(parts[-1]) if len(parts) >= 2 else None

        owner = _Owner(
            full_name=full_name, priority=priority, seq=self._seq,
            role=role, surname=surname,
        )
        self._seq += 1
        self._owners.append(owner)
        index = len(self._owners) - 1

        for var in variations:
            key = _norm(var)
            if not key:
                continue
            owner.variations.add(key)
            kind = 'surname' if (surname and key == surname) else 'other'
            self._claims.setdefault(key, []).append((index, kind))
        # A nickname is a weaker claim than a real name: "Liam" belongs to the
        # classmate Liam Chen before it belongs to the student William.
        for var in nicknames:
            key = _norm(var)
            if not key:
                continue
            owner.variations.add(key)
            self._claims.setdefault(key, []).append((index, 'nickname'))
        # The exact entered name always maps, even if shorter than the
        # variation filter's 3-character floor (students named "Jo").
        owner.variations.add(_norm(full_name))
        return owner

    def _add_org(self, org_name: str) -> _Owner:
        owner = _Owner(
            full_name=org_name, priority=_PRIORITY_ORG, seq=self._seq,
            role='organisation', is_org=True,
        )
        self._seq += 1
        self._owners.append(owner)
        index = len(self._owners) - 1

        candidates = [org_name]
        candidates.extend(
            w for w in org_name.split()
            if len(w) >= 3 and w.lower() not in _ORG_GENERIC_WORDS
        )
        for var in candidates:
            key = _norm(var)
            if not key:
                continue
            owner.variations.add(key)
            self._claims.setdefault(key, []).append((index, 'other'))
        return owner

    def _rebuild(self) -> None:
        """Recompute owner labels, then resolve every claimed variation.

        Two separate passes on purpose. Role numbering and shared-token
        priority resolution are orthogonal jobs, and fusing them risks a
        numbering bug silently corrupting the identity logic rule #44 relies on.
        """
        self._assign_role_labels()
        self._resolve_shared_tokens()

    def _assign_role_labels(self) -> None:
        """Give each owner its label: the role stem, numbered only when shared.

        Numbering is keyed on the FINAL RENDERED STEM across built-in and custom
        roles together. Bucketing per role key instead would let two people who
        both typed "Speech pathologist" — or one assigned [Health professional]
        while another typed that same text — emit identical bare labels and
        become indistinguishable in the output.
        """
        buckets: Dict[str, List[_Owner]] = {}
        for owner in self._owners:
            buckets.setdefault(_norm(owner.stem), []).append(owner)

        for group in buckets.values():
            group.sort(key=lambda o: o.seq)
            if len(group) == 1:
                group[0].label = f'[{group[0].stem}]'
            else:
                for n, owner in enumerate(group, start=1):
                    owner.label = f'[{owner.stem} {n}]'

    def _resolve_shared_tokens(self) -> None:
        """Resolve every claimed variation to a single label."""
        resolved: Dict[str, str] = {}
        for key, claims in self._claims.items():
            if len(claims) == 1:
                resolved[key] = self._owners[claims[0][0]].label
                continue
            distinct = {idx for idx, _ in claims}
            if len(distinct) == 1:
                resolved[key] = self._owners[claims[0][0]].label
                continue
            # Someone's actual name beats someone else's nickname for it.
            real = [c for c in claims if c[1] != 'nickname']
            if real and len(real) < len(claims):
                claims = real
                distinct = {idx for idx, _ in claims}
                if len(distinct) == 1:
                    resolved[key] = self._owners[claims[0][0]].label
                    continue
            # Shared by several people. A surname shared by everyone who claims
            # it is genuinely ambiguous — neither safe nor honest to guess.
            if all(kind == 'surname' for _, kind in claims):
                resolved[key] = SHARED_SURNAME_LABEL
            else:
                owners = sorted(
                    (self._owners[idx] for idx in distinct),
                    key=lambda o: (o.priority, o.seq),
                )
                resolved[key] = owners[0].label
        self._variation_labels = resolved

    # ── Registration ─────────────────────────────────────────────────────

    def register_person(self, full_name: str, role: str = None) -> str:
        """
        Return the label for a person discovered during detection, minting a new
        [Person N] only when they are genuinely someone new.

        Merges when the full names match or one full name is a recognised short
        form of the other ("S. Williams" is "Sarah Williams"). A single-token
        candidate that matches several owners resolves to the highest-priority
        one. A shared token alone never merges two identities.
        """
        full_name = clean_person_name(full_name)
        if not full_name:
            # Not a person — a form label or an extraction span. label_for()
            # still resolves it, from whichever real name it contains.
            return FALLBACK_NAME_LABEL

        norm = _norm(full_name)
        cand_variations, _ = generate_name_variations(full_name, include_nicknames=False)
        cand_norms = {_norm(v) for v in cand_variations if v.strip()}
        cand_norms.add(norm)

        # "Marcus Van" (what a contextual rule captures from "Parent: Marcus
        # Van Der Berg") is the start of a known full name, not a new person.
        cand_tokens = norm.split()

        def _is_prefix_of(owner_name: str) -> bool:
            owner_tokens = _norm(owner_name).split()
            return (len(cand_tokens) >= 2 and len(owner_tokens) > len(cand_tokens)
                    and owner_tokens[:len(cand_tokens)] == cand_tokens)

        matched = [
            (index, owner) for index, owner in enumerate(self._owners)
            if not owner.is_org
            and (norm in owner.variations or _norm(owner.full_name) in cand_norms
                 or _is_prefix_of(owner.full_name))
        ]
        if matched:
            matched.sort(key=lambda pair: (pair[1].priority, pair[1].seq))
            index, owner = matched[0]

            # Record the surface forms this candidate introduces. Without this,
            # a merge is forgotten the moment it returns: registering
            # "S. Williams" then "Sarah Williams" merges correctly, but
            # "Sarah W." is then unrecognised and mints a SECOND [Person N] for
            # the same human — two labels for one person, and two rows in the
            # key file. Only genuinely new forms are claimed; a form someone
            # else already claims keeps its existing resolution, or adding it
            # here would quietly break the shared-surname rule.
            # A bare first name seen before the full name ("Sarah" on line 1,
            # "Sarah Williams" on line 3) registered an owner with no surname,
            # so the surname claimed here was kind 'other' and a shared
            # "Williams" never became [Family name].
            cand_parts = full_name.split()
            if owner.surname is None and len(cand_parts) >= 2:
                owner.surname = _norm(cand_parts[-1])
            for variation in cand_norms:
                if variation and variation not in self._claims:
                    owner.variations.add(variation)
                    kind = ('surname' if owner.surname and variation == owner.surname
                            else 'other')
                    self._claims[variation] = [(index, kind)]

            # Prefer the fullest form as the display name, so the key file says
            # "Sarah Williams" rather than whichever abbreviation appeared first.
            if _name_fullness(full_name) > _name_fullness(owner.full_name):
                owner.full_name = full_name

            self._rebuild()
            return owner.label

        # DEFAULT_ROLE, not a label string. A rendered label here would not be a
        # valid ROLE_LABELS key, so `stem` would silently fall back to the
        # default anyway — the right label for the wrong reason, and an invalid
        # role leaking out through /api/deidentify/people.
        owner = self._add_person(full_name, DEFAULT_ROLE, _PRIORITY_PERSON)
        self._rebuild()
        return owner.label

    # ── Lookup ───────────────────────────────────────────────────────────

    def label_for(self, match_text: str, category: str = '') -> str:
        """Label to substitute for one detected PII string."""
        key = _POSSESSIVE_RE.sub('', _norm(match_text))
        if key in self._variation_labels:
            return self._variation_labels[key]
        if category in CATEGORY_LABELS:
            return CATEGORY_LABELS[category]
        cl = (category or '').lower()
        if 'organisation' in cl or 'organization' in cl:
            return '[organisation]'
        if is_person_category(category):
            # An extraction span like "Billy Bob        Date of Birth" is still
            # the student — resolve it from the longest real name inside it, so
            # one child does not end up with two labels in the same document.
            # Except an ignored name: "Anna Baker" is not Tom Baker.
            contained = None if match_text in self.ignored else self._label_from_contained(key)
            if contained:
                return contained
            return FALLBACK_NAME_LABEL
        return FALLBACK_LABEL

    def should_replace(self, match_text: str, category: str = '') -> bool:
        """
        Whether a detected item is worth substituting at all.

        Everything is replaced except one case: a person-category match that is
        purely a form-label word AND is not a name this map knows. Those exist
        only because contextual detection is deliberately generous, and
        replacing them costs meaning while gaining no privacy — see
        _is_form_label.

        Structured PII, known people, and spans that CONTAIN a known person are
        never skipped, so this cannot cause an under-removal.
        """
        if not is_person_category(category):
            return True
        key = _POSSESSIVE_RE.sub('', _norm(match_text))
        if key in self._variation_labels:
            return True
        if self._label_from_contained(key):
            return True
        return not _is_form_label(key)

    def _label_from_contained(self, key: str):
        """Label of the longest known variation appearing inside `key`."""
        tokens = key.split()
        if len(tokens) < 2:
            return None
        best_len, best_label = 0, None
        for variation, label in self._variation_labels.items():
            phrase = variation.split()
            if len(phrase) > best_len and _contains_phrase(tokens, phrase):
                best_len, best_label = len(phrase), label
        return best_label

    def _find_owner(self, full_name: str) -> Optional['_Owner']:
        """Locate an owner by any written form of their name."""
        cleaned = clean_person_name(full_name) or (full_name or '').strip()
        if not cleaned:
            return None
        norm = _norm(cleaned)
        candidates, _ = generate_name_variations(cleaned, include_nicknames=False)
        cand_norms = {_norm(v) for v in candidates if v.strip()} | {norm}
        matched = [
            owner for owner in self._owners
            if norm in owner.variations or _norm(owner.full_name) in cand_norms
        ]
        if not matched:
            return None
        matched.sort(key=lambda o: (o.priority, o.seq))
        return matched[0]

    def resolve_owner_name(self, text: str) -> Optional[str]:
        """The canonical full name of whoever `text` refers to, or None.

        Public because the API layer groups detected occurrences by person to
        gather the context a role suggestion is drawn from.
        """
        owner = self._find_owner(text)
        return owner.full_name if owner else None

    def assign_role(self, full_name: str, role_key: str,
                    custom_label: str = None) -> Optional[str]:
        """
        Apply the user's answer from the classification screen.

        Resolves through the same merge rule as everything else, so answering
        for "Ms Williams" also answers for "Sarah Williams".
        """
        owner = self._find_owner(full_name)
        if owner is None or owner.role == 'student':
            # The subject of the report is never reclassified.
            return None
        if custom_label:
            safe = self.sanitise_custom_role(custom_label)
            # A name nobody has told the app about cannot be recognised, so a
            # word it does not know is refused too.
            if safe and has_unknown_word(safe):
                safe = None
            owner.custom_label = safe
            owner.role = role_key if role_key in ROLE_LABELS else DEFAULT_ROLE
            if safe is None:
                owner.role = DEFAULT_ROLE
        else:
            owner.custom_label = None
            owner.role = role_key if role_key in ROLE_LABELS else DEFAULT_ROLE
        self._rebuild()
        return owner.label

    def sanitise_custom_role(self, text: str) -> Optional[str]:
        """
        Reduce a user-typed role to a safe label stem, or None if unusable.

        A custom role is free text going straight into a label, so it is the one
        place rule #42 could be bypassed by an honest mistake — a teacher typing
        "Billy's mum" or "Sarah's colleague" as a role. Rejected if it contains
        ANY owner's name variation, checked with the same whole-word helper
        redaction verification uses so "Ann" inside "Annual" is not a false
        positive and hyphen/space variants are still caught. Role text is
        written loosely, so role_labels also refuses inflected forms ("Billys
        mum"), every nickname and initials.
        """
        cleaned = ' '.join((text or '').split())
        if not cleaned or len(cleaned) > MAX_CUSTOM_ROLE_LEN:
            return None
        if not re.fullmatch(r"[A-Za-z][A-Za-z '’-]*", cleaned):
            return None

        # any_case on purpose: a label must not contain a name in ANY case,
        # so the case rules that protect "do", "he" and "young" in running
        # text (case_rules) do not apply here.
        owners = [o for o in self._owners if not self._is_found_job(o)]
        for owner in owners:
            for variation in owner.variations:
                if len(variation) >= 2 and _pii_visible_in_text(variation, cleaned, any_case=True):
                    return None
        people = [o.full_name for o in owners if not o.is_org] + self.ignored.names
        if holds_name_part(cleaned, people) or holds_initials(cleaned, people):
            return None
        organisations = [v for o in self._owners if o.is_org for v in o.variations
                         if ' ' not in v]
        if holds_name_part(cleaned, organisations, nicknames=False):
            return None
        return cleaned[0].upper() + cleaned[1:]

    def people(self) -> List['PersonInfo']:
        """Discovered and user-entered people, for the classification screen.

        Excludes the student (never reclassified) and organisations.
        """
        out = []
        for owner in sorted(self._owners, key=lambda o: o.seq):
            if owner.is_org or owner.role == 'student':
                continue
            source = ('entered' if owner.priority in (_PRIORITY_PARENT, _PRIORITY_FAMILY)
                      else 'detected')
            out.append(PersonInfo(
                full_name=owner.full_name, label=owner.label, role=owner.role,
                custom_label=owner.custom_label, source=source,
            ))
        return out

    def known_names(self) -> List[str]:
        """
        Every written form of the people a label must not name: those entered,
        those found (a job found as a person aside) and those marked ignored.
        """
        names = list(self.ignored.names)
        for owner in self._owners:
            if not owner.is_org and not self._is_found_job(owner):
                names += [owner.full_name, *owner.variations]
        return names

    @staticmethod
    def _is_found_job(owner: _Owner) -> bool:
        """A job detection took for a person. A name someone typed in never is."""
        return owner.priority == _PRIORITY_PERSON and is_job_title(owner.full_name)

    def custom_labels(self) -> List[str]:
        """The role texts a person typed that are in use, for verification."""
        return sorted({o.custom_label for o in self._owners if o.custom_label})

    def all_labels(self) -> Set[str]:
        """Every label this map can emit — used to guard against re-matching."""
        labels = {o.label for o in self._owners}
        labels.update(CATEGORY_LABELS.values())
        labels.update({SHARED_SURNAME_LABEL, FALLBACK_NAME_LABEL,
                       FALLBACK_LABEL, '[organisation]'})
        return labels

    def key_entries(self) -> List[Tuple[str, str]]:
        """(label, real name) pairs for the key file, in discovery order."""
        return [(o.label, o.full_name)
                for o in sorted(self._owners, key=lambda o: o.seq)]

    def ambiguity_notes(self) -> List[str]:
        """
        Plain-English notes on every name shared by more than one person, so the
        teacher can sanity-check how the AI read the de-identified text.
        """
        notes = []
        for key, claims in sorted(self._claims.items()):
            distinct = sorted({idx for idx, _ in claims})
            if len(distinct) < 2:
                continue
            label = self._variation_labels.get(key, '')
            others = ', '.join(
                f'"{self._owners[i].full_name}" {self._owners[i].label}'
                for i in distinct
            )
            notes.append(
                f'"{key}" is shared by {others} — on its own it was labelled {label}.'
            )
        return notes
