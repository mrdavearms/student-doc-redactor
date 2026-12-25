"""
Whether the words of a role label could name somebody (rules 42 and 52).

A custom role is the one label a person types, so it is judged far more
strictly than running text. Refusing too much is fine: the screen asks for a
role that names no one. Two questions are kept apart:

- holds_name_part: does it hold a name the app knows, in any of the ways people
  write one ("Meis mum", "OBriens aide", "Willie")?
- has_unknown_word: does it hold a word that is neither ordinary English nor a
  known role word? It may be a name nobody has told the app about.
"""

import re
import unicodedata
from typing import Iterable, List, Set

from common_words import COMMON_WORDS
from nickname_map import NICKNAME_MAP, REVERSE_NICKNAME_MAP
from pii_detector import _normalise_text

# Role words that are not in COMMON_WORDS (which has none under three letters).
ROLE_WORDS = frozenset("""
    aide aides audiologist babysitter carer carers chaplain colleague coordinator
    counsellor consultant dietitian fosterer grandma grandpa granny guardian
    interpreter kinder kindergarten librarian mentor midwife mum mums nan nana nanna
    neighbour neuropsychologist occupational optometrist orthodontist orthoptist
    osteopath paediatric paediatrician pathologist pediatrician physio
    physiotherapist planner podiatrist pop psychiatrist psychologist receptionist
    reviewer sibling stepbrother stepdad stepfather stepmother stepmum stepsister
    therapist tutor wellbeing welfare neurologist cardiologist chiropractor
    coworker caseworker caregiver cousin aunt aunty auntie uncle dad mother father
    gp ot ndis ea es ap lo it pe hr cso mch camhs dffh orange door
    a an at by for in no of on or the to and with my his her its
""".split())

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


def _is_ordinary(word: str) -> bool:
    return word in COMMON_WORDS or word in ROLE_WORDS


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
    for chunk in _normalise_text(label).split():
        owner = re.fullmatch(r"(.+?)'s?", chunk)
        if owner and _plain(owner.group(1)).lower() not in _POSSESSORS:
            return True
        for word in _words(owner.group(1) if owner else chunk):
            word = word.lower()
            if not _is_ordinary(word) and not re.fullmatch(r"\w{3,}(ologist|therapist)s?", word):
                return True
    return False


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
