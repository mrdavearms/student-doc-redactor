"""
The last check on the roles a person typed, for documents and pasted text.

Labels are stripped before the output is checked for names, so a name inside
one is invisible to every other check. This one does not trust the sanitiser.
"""

import re
from typing import Iterable, List

from src.core.pii_orchestrator import find_person_entities
from src.core.role_labels import has_unknown_word, labels_carrying_names, without_role_words


def labels_naming_someone(pmap, selected_names: Iterable[str]) -> List[str]:
    """
    The typed labels that name anyone in the run: a selected, entered or ignored
    person, or somebody the app was never told about but reads as a person.
    """
    labels = pmap.custom_labels()
    names = pmap.known_names() + [
        n for n in map(without_role_words, selected_names) if n]
    flagged = set(labels_carrying_names(labels, names))
    for label in labels:
        # "Nan" alone can read as a person, so role words do not count.
        if any(has_unknown_word(found)
               for form in {label, label.title()} for found in find_person_entities(form)):
            flagged.add(label)
    return [label for label in labels if label in flagged]


def uses_label(rendered: str, label: str) -> bool:
    """Whether "[Meis mum 2]" is the typed label "Meis mum"."""
    return re.fullmatch(rf"\[{re.escape(label)}(?: \d+)?\]", rendered) is not None
