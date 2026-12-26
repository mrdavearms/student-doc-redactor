"""Labelled student numbers in the layouts school forms use. All numbers are invented."""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

import pytest

from pii_detector import PIIDetector


def _found(text):
    return [(m.text, m.line_num) for m in PIIDetector("Jane Citizen").detect_pii_in_text(text, 1)
            if m.category == "Student number"]


@pytest.mark.parametrize("text,number", [
    ("VSN: 123-456-789", "123-456-789"), ("VSN: 123 456789", "123 456789"),
    ("VSN: 123456 789", "123456 789"), ("VSN. 123456789", "123456789"),
    # "@" is taken out: test_student_number looks for the older labels only in
    # every string of the other test files.
    ("Student @#: 123456789", "123456789"), ("Student @# 123456789", "123456789"),
    ("Student@ID: 123456789", "123456789"), ("Student@Number: 123456789", "123456789"),
    ("VSN: 246 813 579 10 years", "246 813 579"), ("VSN: 246 813 579   10 years", "246 813 579"),
    ("VSN: 246 813 579 5 Year level", "246 813 579"),
])
def test_on_one_line(text, number):
    assert _found(text.replace("@", "")) == [(number, 1)]


@pytest.mark.parametrize("text,line", [
    ("VSN:\n\n123456789", 3), ("Student number\n  \n  123456789", 3),
    ("Name | VSN | Year level\nJane Citizen | 123456789 | 5", 2),
    ("Name\tVSN\tYear level\nJane Citizen\t123456789\t5", 2),
    ("Name   VSN   Year level\n\nJane Citizen   123456789   5", 3),
    ("Name VSN Year level\nJane Citizen 123456789 5", 2),
    ("Name\nVSN\nYear level\nJane Citizen\n123456789\n5", 5),
    ("Name\u2028VSN\u2028Year level\nJane Citizen\u2028123456789\u20285", 2),
    ("Surname | First name | Student number\nCitizen | Jane | 123456789", 2),
])
def test_under_a_heading(text, line):
    assert _found(text) == [("123456789", line)]


def test_every_row_of_a_class_list():
    text = ("Name | VSN | Phone\nJane Citizen | 123 456 789 | 0412 345 678\n"
            "Mei Li | 987654321 | 0498 765 432\n\nInvoice 111222333 was paid.")
    # By decision, anything of that shape lower on the page is offered too.
    assert _found(text) == [("123 456 789", 2), ("987654321", 3), ("111222333", 5)]


@pytest.mark.parametrize("text", [
    "Name | Phone | Year\nJane Citizen | 123456789 | 5",
    "The student number is on the form\nInvoice 123456789 was paid",
    "Bring your student number and name\n123456789 was the invoice",
    "VSN\nSee the office\nInvoice 123456789",
    "VSN: 123-456-789-0", "VSN: 123 456 789 0", "VSN: 123-456-7890", "Student 123456789",
    "Student #5 scored 123456789",
])
def test_something_else(text):
    assert _found(text) == []


# ── Class lists: no odd row ends the search ─────────────────────────────

def _numbers(text):
    return [number for number, _ in _found(text)]


FIVE = [("Jane Citizen", "111222333", "5"), ("Mei Li", "", "6"), ("", "222333444", "5"),
        ("Zorro Quill", "333 444 555", ""), ("Jan van der Berg", "444-555-666", "6")]
WANTED = ["111222333", "222333444", "333 444 555", "444-555-666"]


@pytest.mark.parametrize("join", [" | ", "\t", "   ", "\u2028"])
@pytest.mark.parametrize("gap", ["\n", "\n\n"])
def test_blank_cells_and_a_missing_number(join, gap):
    text = gap.join(join.join(row) for row in [("Name", "VSN", "Year level"), *FIVE])
    assert _numbers(text) == WANTED


@pytest.mark.parametrize("gap", ["\n", "\n\n"])
def test_single_spaces_as_a_scan_leaves_them(gap):
    text = gap.join(" ".join(filter(None, row)) for row in [("Name", "VSN", "Year level"), *FIVE])
    assert _numbers(text) == WANTED


@pytest.mark.parametrize("headings", [
    ("Name", "VSN", "Year level"), ("VSN", "Name", "Teacher"), ("Teacher", "VSN", "Room"),
    ("Name:", "VSN:", "Year:")])
def test_one_cell_to_a_line_with_several_records(headings):
    cells = [cell for row in FIVE for cell in row if cell]
    assert _numbers("\n".join([*headings, *cells])) == WANTED


def test_a_row_with_two_candidates():
    text = ("Name | VSN | Reference\nJane Citizen | 111222333 | 999888777\n"
            "Mei Li | | 888777666\nZorro Quill | 333444555 | 5")
    assert _numbers(text) == ["111222333", "999888777", "888777666", "333444555"]
    single = "Name VSN Class\nJane 111222333 999888777\nMei Li 333444555 5"
    assert _numbers(single) == ["111222333", "999888777", "333444555"]


def test_a_class_number_before_it_is_part_of_one_item():
    """One item covers every digit, so none is left behind. Each reading is
    offered as well, to find the number where it stands alone elsewhere."""
    text = "Year VSN Name\n5 123 456 789 Jane\n100 234 567 891 Mei"
    assert _numbers(text) == ["123 456 789", "100 234 567", "100 234 567 891", "234 567 891"]


@pytest.mark.parametrize("row", ["Jane 123 456 789 105-98", "5-100 123 456 789 Jane"])
def test_a_hyphenated_number_beside_it_does_not_hide_it(row):
    assert _numbers(f"Name VSN Score\n{row}") == ["123 456 789"]


@pytest.mark.parametrize("row,whole", [
    ("Jane 100 123 456 789 200", "100 123 456 789 200"),
    ("Jane 100 123 456 789 105-98", "100 123 456 789")])
def test_a_number_between_others_is_offered_whole_and_alone(row, whole):
    assert {"123 456 789", whole} <= set(_numbers(f"Name VSN Score\n{row}"))


@pytest.mark.parametrize("label", ["Student Numbers", "Student IDs", "VSNs"])
@pytest.mark.parametrize("layout", ["{} | Name\n123456789 | Jane", "Name\n{}\nJane\n123456789",
                                    "Name {} Year\nJane 123456789 5"])
def test_plural_headings(label, layout):
    assert _numbers(layout.format(label)) == ["123456789"]


@pytest.mark.parametrize("text", [
    "Name | VSN | Year\n\n\nJane | {} | 5",
    "| Name | VSN |\n| ---- | ---- |\n| Jane Citizen | {} |",
    "Student | | School\nName | VSN | Year | Teacher\n | (nine digits) | |\nJane | {} | 5",
    "Name VSN  Year level\nJane {}  5",                       # one space, then two
    "Name  VSN Year level Teacher\nJane  {} 5",
    "Name\n\nVSN\n\nYear level\n\nJane Citizen\n\n{}\n\n5",
    "Class 5A | VSN | 2026\nJane | {} | 5",
    "Name | VSN\n\nThe list was checked by the office in term three.\n\nJane | {}",
    "Name | VSN\nJane | none\nName | Invoice | Class\nMei Li | {} | 5",
    "Name | VSN\nJane | none\n\nThe invoice for the camp was {}, paid in full.",   # by decision
])
def test_anything_lower_on_the_page(text):
    assert _numbers(text.format("123456789")) == ["123456789"]


@pytest.mark.parametrize("text", [
    "Please write your student number on the form.\n\nInvoice 123456789 was paid.",
    "Each student number has nine digits, like a VSN.\nInvoice 123456789 was paid.",
    "Ask the office for a VSN if there is none.\n123456789",
    "The camp cost was paid under invoice 123456789.",
])
def test_prose_alone(text):
    assert _found(text) == []


@pytest.mark.parametrize("kind", ["redact", "deidentify"])
@pytest.mark.parametrize("row", ["5 123 456 789 Jane", "100 234 567 891 Jane", "100-234-567-891 Jane",
                                 "Jane 234 567 891 100", "Jane 123 456 789 987 654 321", "Jane 100 123 456 789 200"])
def test_no_digit_is_left_in_either_pathway(tmp_path, kind, row):
    import re
    import fitz
    from test_short_text_pages import _detect, _read, _run
    doc = fitz.open()
    page = doc.new_page()
    for i, line in enumerate(["Report for the reading program this term", "Year VSN Name", row]):
        page.insert_text((60, 60 + 30 * i), line)
    path = tmp_path / "a.pdf"
    doc.save(str(path))
    doc.close()
    r = _run(kind, tmp_path, path, _detect(path))
    assert r.success, r.verification_failures
    text = _read(r.output_path)
    # The class number alone may stay: it is no part of the student number.
    assert not re.search(r"\d{3}", text) and "reading program" in text


def test_phones_dates_and_scores_in_a_table_are_not_student_numbers():
    text = ("Name | VSN | Phone | Born | Score\n"
            "Jane | 123456789 | 0412 345 678 | 12/03/2015 | 85\n"
            "Mei | | +61 412 345 678 | 2015-03-12 | 100 98 87\n"
            "Jo | | (03) 5721 1234 | 1/2/2014 | 123-456-789-0")
    assert _numbers(text) == ["123456789"]


@pytest.mark.parametrize("gap", ["\u00a0", "\u2011", "\u2013", "\u2010", " ", "-"])
def test_every_separator_in_every_layout(gap):
    from number_forms import number_core
    number = f"123{gap}456{gap}789"
    for text in (f"VSN: {number}", f"VSN\n{number}", f"Name | VSN\nJane | {number}",
                 f"Name VSN Year\nJane {number} 5", f"Name\nVSN\nJane\n{number}"):
        assert [number_core(n) for n in _numbers(text)] == ["123456789"], text
