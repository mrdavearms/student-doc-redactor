"""
"Mr Vo" is somebody. The language model often does not tag a two-letter
surname, and its hits under three letters are dropped, so nobody was offered
"Vo" unless the teacher typed it. A title in front of it is evidence enough.
"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

import pytest

from pii_detector import PIIDetector
from pii_orchestrator import PIIOrchestrator
from src.core.pseudonym_map import is_person_category
from test_student_number import _fixture_strings

CATEGORY = "Person name (after a title)"


def _found(text, engine=None):
    engine = engine or PIIDetector("Jane Citizen")
    return [m.text for m in engine.detect_pii_in_text(text, 1) if m.category == CATEGORY]


@pytest.mark.parametrize("text,name", [
    *[(f"I spoke with Mr {n} today.", n) for n in
      ("Vo", "Ng", "Li", "Wu", "Xu", "Do", "Le", "Ho")],
    *[(f"{t} Vo attended.", "Vo") for t in
      ("Mr", "Mrs", "Ms", "Miss", "Mx", "Dr", "Prof", "Mr.", "Dr.", "Prof.", "Professor")],
    ("Mr and Mrs Vo came.", "Vo"),
    ("Mr Vo's report", "Vo"),
    ("Teacher: Ms Vo", "Vo"),
    ("(Mr Vo)", "Vo"),
    ("Mrs O'Brien rang.", "O'Brien"),
    ("Mrs O\u2019Brien rang.", "O'Brien"),
    ("Ms Smith-Jones rang.", "Smith-Jones"),
    ("Dr \u00d6zil rang.", "\u00d6zil"),
    ("MEETING WITH MR VO", "VO"),
    ("REPORT BY DR NG", "NG"),
    ("Dr No is a film.", "No"),
    ("Mr It fixed it.", "It"),
])
def test_offered(text, name):
    assert _found(text) == [name]


@pytest.mark.parametrize("text", [
    "Mr vo", "the mr", "Mr V", "Mr 12", "Mr", "Mr\nVo", "Mr, Vo", "Mr / Mrs / Ms",
    "Mr Mrs Ms Miss Dr", "Amr Vo", "HDr Vo",
    # A street
    "2 Smith Dr Kew", "Unit 4, 12a Old Mill Dr Wangaratta", "15 Smith Dr. Kew VIC 3101",
    # The verb, and headings
    "Miss Monday and you miss the test.", "Miss School, Miss Out", "MISS OUT", "Miss Any Class",
    # A form's own labels, software, courses
    "Ms Name:", "Mr Surname", "MS Word", "MS Teams", "Prof Development", "PROF LEARNING",
])
def test_not_offered(text):
    assert _found(text) == []


def test_a_doctor_after_a_number_that_is_not_an_address():
    assert _found("On 12 March Dr Ng rang.") == ["Ng"]
    assert _found("Year 7 Dr Ng rang.") == ["Ng"]


def test_it_is_a_medium_confidence_person():
    m, = [m for m in PIIDetector("Jane Citizen").detect_pii_in_text("Mr Vo came.", 1)
          if m.category == CATEGORY]
    assert m.confidence_label == "medium" and is_person_category(m.category)


def test_the_whole_engine_offers_it_once_and_keeps_its_own_better_rows():
    engine = PIIOrchestrator("Jane Citizen", require_ner=True)
    rows = engine.detect_pii_in_text("Mr Vo came. Mrs Sarah Williams rang Mr Williams.", 1)
    assert [m.text for m in rows].count("Vo") == 1
    assert [m.category for m in rows if m.text == "Williams"] != [CATEGORY]


def test_every_offer_in_the_other_tests_follows_a_title():
    """The false-positive sweep, over every string in the other tests."""
    detector, seen = PIIDetector("Jane Citizen"), 0
    for name, text in _fixture_strings():
        if name == os.path.basename(__file__):
            continue
        seen += 1
        for found in _found(text, detector):
            assert any(w in text.lower() for w in
                       ("mr", "ms", "miss", "mx", "dr", "prof")), (name, text)
            assert found[0].isupper()
    assert seen > 1000


@pytest.mark.parametrize("text,offered", [
    ("Seen by Mr Minh Vo today.", {"Minh", "Minh Vo", "Vo"}),
    ("Dr Mei Li-Chen wrote", {"Mei", "Mei Li-Chen", "Li-Chen"}),
    ("Ms Jan van der Berg rang", {"Jan"}),
    ("Mr Vo Will ring", {"Vo"}),
    ("Mrs Vo Phone 5551", {"Vo"}),
    ("Mr Vo The report", {"Vo"}),
])
def test_a_first_name_between_the_title_and_the_surname(text, offered):
    from pii_detector import PIIDetector
    assert {m.text for m in PIIDetector("Jane Citizen").detect_pii_in_text(text, 1)
            if m.category == "Person name (after a title)"} == offered


def test_li_and_li_in_capitals_on_one_line_are_two_items():
    """They match as written (rule 7), so either alone leaves the other."""
    from pii_orchestrator import PIIOrchestrator
    rows = PIIOrchestrator("Mei Li", require_ner=True).detect_pii_in_text("Mr LI met Li", 1)
    assert {"LI", "Li"} <= {m.text for m in rows}
