"""
Whether the words of a role label could name somebody (rules 42 and 52).

A custom role is the one label a person types, so it is judged far more
strictly than running text. Refusing too much is fine: the screen asks for a
role that names no one. Two questions are kept apart:

- holds_name_part: does it hold a name the app knows, in any of the ways people
  write one ("Meis mum", "OBriens aide", "Willie")?
- has_unknown_word: does it hold a word outside the role vocabulary? It may be
  a name nobody has told the app about.
"""

import re
import unicodedata
from typing import Iterable, List, Set

from common_words import COMMON_WORDS
from nickname_map import NICKNAME_MAP, REVERSE_NICKNAME_MAP
from pii_detector import _normalise_text

# Every word a typed role may use. Written out by hand, not taken from
# COMMON_WORDS: that list holds names that are also words ("Grace", "Young",
# "Smith"), so "Grace mum" would pass. Never add a word that is also a name.
ROLE_WORDS = frozenset("""
    aunt aunty auntie babysitter brother carer carers caregiver child children cousin
    dad daughter family father fosterer godfather godmother godparent grandad
    granddad granddaughter grandfather grandma grandmother grandpa grandparent
    grandparents grandson granny guardian guardians half husband kin kinship mother mum
    mummy mums nan nana nanna nanny nephew niece parent parents partner pop relative
    sibling siblings sister son spouse step stepbrother stepdad stepdaughter stepfather
    stepmother stepmum stepsister stepson twin uncle wife

    acquaintance classmate classmates flatmate friend friends housemate neighbour
    neighbours peer peers roommate teammate boyfriend girlfriend

    adviser advisor advocate agent aide aides analyst assessor assistant audiologist
    boss caseworker chair chaplain cleaner clinician coach colleague colleagues
    consultant contact contractor coordinator counsellor coworker dentist deputy dietician
    dietitian director doctor driver educator employee employer examiner expert
    facilitator instructor interpreter interviewer inspector landlord lawyer
    lead leader learner librarian magistrate manager member mentor midwife minister nurse
    nutritionist officer official operator optometrist orthodontist orthoptist orthotist
    osteopath owner paediatrician paramedic pathologist pediatrician person pharmacist
    physician physio physiotherapist planner podiatrist police practitioner principal
    professional professor provider psychiatrist psychologist receptionist registrar
    representative researcher reviewer secretary social specialist staff student students
    supervisor supporter surgeon teacher teachers technician therapist trainee trainer
    translator treasurer tutor volunteer witness worker workers

    after afternoon allied before behaviour behavioural behavioral boarding boys
    bus campus canteen care case centre classroom clinic clinical club community
    council crossing cultural curriculum daycare department development
    developmental disability district early education educational emergency english
    environment exam excursion external first aid girls health hearing high home hospital
    inclusion inclusive integration intervention kinder kindergarten kitchen
    language learning legal level library literacy local main maths mathematics medical
    mental middle mobility music numeracy nursing occupational office outside
    paediatric pediatric play playground preschool primary private program project
    protection psychology public reading regional relief representative respite room
    school science second secondary senior service services speech special sport sports
    substitute support swimming team therapy transition transport treating visiting
    vision visual welfare wellbeing woodwork year youth

    acting adult casual class current elder eldest emergency former full older
    other new next old past previous same temporary time part unknown usual younger
    youngest

    gp ot ndis ea es ap pe hr cso mch camhs dffh sso tafe vce

    and at by for from in of on or the who with her his its our their
""".split())

# "Foster" is also a surname, so it counts only in front of one of these.
_FOSTERED = r"(?:brother|care|carer|child|dad|family|father|mother|mum|parent|sister)s?"

# Whose something may be: "Child's aunt". Any other "X's" may be a person.
_POSSESSORS = frozenset("""
    aunt brother carer child children cousin dad family father grandparent
    guardian mother mum nan parent parents pop sibling sister student students
    teacher uncle women men girls boys school
""".split())

# Parts of a selected name that say nothing about who it is.
_NOT_TELLING = frozenset("""
    mr mrs ms miss mx dr doctor prof professor sir madam rev master
    of the and van der de la le den von
""".split())


def _plain(text: str) -> str:
    """Without accents, apostrophes or invisible characters."""
    text = unicodedata.normalize('NFD', _normalise_text(text or ''))
    return ''.join(c for c in text if unicodedata.category(c) not in ('Mn', 'Cf')
                   and c not in "'\u02bc\u02bb`\u00b4\u2032")


def _words(text: str) -> List[str]:
    return re.findall(r"[^\W\d_]+", _plain(text))


def _stems(word: str) -> Set[str]:
    """The word, and what it is without the endings people put on a name."""
    out, todo = set(), [word]
    while todo:
        w = todo.pop()
        if w in out:
            continue
        out.add(w)
        todo += [w[:-len(end)] for end in ('ies', 'es', 's', 'ie', 'y')
                 if w.endswith(end) and len(w) - len(end) >= 2]
        if w.endswith('ies') and len(w) > 4:
            todo.append(w[:-3] + 'y')
    return out


def _is_role_word(word: str) -> bool:
    return (word in ROLE_WORDS
            or bool(re.fullmatch(r"[a-z]{3,}(ologist|therapist)s?", word)))


def _is_ordinary(word: str) -> bool:
    """Only for telling "Annual" from Ann. It says nothing about who is named."""
    return word in COMMON_WORDS or _is_role_word(word)


def _written_forms(label: str) -> Set[str]:
    """Each word in lower case, and the words a hyphen joins, put together."""
    forms = {w.lower() for w in _words(label)}
    forms |= {''.join(_words(chunk)).lower() for chunk in label.split()}
    forms.discard('')
    return forms


def _is_name_word(word: str, part: str) -> bool:
    """Whether a label word is a name part, or starts with one."""
    if len(part) <= 2:
        return word in (part, part + 's')
    if part in _stems(word) or (word in _stems(part) and len(word) >= 3):
        return True
    # "Annual" is not Ann, but "Annabels" and "Annwen" might be.
    return word.startswith(part) and not _is_ordinary(word)


def _name_parts(name: str) -> Set[str]:
    """Every word of a name, each half of a hyphen, and the words run together."""
    parts = {w.lower() for w in _words(name)}
    parts |= {''.join(_words(chunk)).lower() for chunk in name.split()}
    return {p for p in parts if len(p) >= 2 and p not in _NOT_TELLING}


def _short_forms(part: str) -> Set[str]:
    """
    Every nickname of a given name, both ways. Unlike detection's list this
    keeps the ones that are ordinary words ("Will", "Bill", "Art").
    """
    formal = {part, *REVERSE_NICKNAME_MAP.get(part, [])}
    return formal | {nick for name in formal for nick in NICKNAME_MAP.get(name, [])}


def holds_name_part(label: str, names: Iterable[str], nicknames: bool = True) -> bool:
    """Whether any word of the label is, or starts with, part of a name."""
    words = _written_forms(label)
    for name in names:
        parts = _name_parts(name)
        if nicknames:
            parts = {form for p in parts for form in _short_forms(p)}
        if any(_is_name_word(w, p) for w in words for p in parts):
            return True
    return False


def holds_initials(label: str, names: Iterable[str]) -> bool:
    """Whether the label holds a person's initials: "BB aide", "Mum of B B"."""
    joined = re.sub(r"(?<![^\W\d_])([^\W\d_])[\s.]+(?=[^\W\d_](?![^\W\d_]))", r"\1", _plain(label))
    found = {w[:-1] if len(w) > 2 and w.endswith('s') else w for w in _words(joined)}
    for name in names:
        words = [w for w in re.split(r"\s+", _plain(name)) if w]
        if len(words) < 2:
            continue
        everyone = ''.join(w[0] for w in words).upper()
        if {everyone, everyone[0] + everyone[-1]} & {w for w in found if w.isupper()}:
            return True
    return False


def has_unknown_word(label: str) -> bool:
    """
    Whether any word might be a name the app has not been told about. Any case,
    because the first letter of a label is made a capital anyway.
    """
    label = re.sub(rf"\bfoster (?={_FOSTERED}\b)", '', _normalise_text(label), flags=re.IGNORECASE)
    for chunk in label.split():
        owner = re.fullmatch(r"(.+?)'s?", chunk)
        if owner and _plain(owner.group(1)).lower() not in _POSSESSORS:
            return True
        for word in _words(owner.group(1) if owner else chunk):
            if not _is_role_word(word.lower()):
                return True
    return False


def is_job_title(name: str) -> bool:
    """
    Whether EVERY word is a role word. "Speech Pathologist", picked up as a
    person, names nobody and must not stop anyone being given that role. "Nana
    Mensah" and "Son Nguyen" are people, and all of each name counts.
    """
    words = _words(name)
    return bool(words) and all(_is_role_word(w.lower()) for w in words)


def labels_carrying_names(labels: Iterable[str], selected_names: Iterable[str]) -> List[str]:
    """
    The typed labels that hold part of a selected name, any case, apostrophes
    ignored. Verification asks this, so a name in a label sets the file aside
    even if the check on the way in missed it.
    """
    parts = {p for name in selected_names for p in _name_parts(name)}
    return [label for label in labels
            if any(_is_name_word(w, p) or (len(p) >= 3 and p in w and not _is_ordinary(w))
                   for w in _written_forms(label) for p in parts)]


# Words that mean a candidate is a form label or a run-together extraction span,
# not a person. Chosen to avoid plausible Australian surnames.
_NOT_A_PERSON_TOKEN = {
    'email', 'phone', 'mobile', 'telephone', 'address', 'date', 'birth', 'dob',
    'medicare', 'crn', 'ndis', 'abn', 'passport', 'number', 'details',
    'signature', 'contact', 'guardian', 'parent', 'student', 'teacher',
    'school', 'report', 'term', 'information', 'assessment',
}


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
