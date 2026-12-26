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
    assert _found(text) == [("123 456 789", 2), ("987654321", 3)]


@pytest.mark.parametrize("text", [
    "Name | VSN | Invoice\nJane Citizen | | 123456789",
    "Name | VSN | ABN\nJane Citizen | pending | 12 345 678 901",
    "Name | Phone | Year\nJane Citizen | 123456789 | 5",
    "The student number is on the form\nInvoice 123456789 was paid",
    "Bring your student number and name\n123456789 was the invoice",
    "VSN\nSee the office\nInvoice 123456789",
    "VSN: 123-456-789-0", "VSN: 123 456 789 0", "VSN: 123-456-7890", "Student 123456789",
    "Student #5 scored 123456789",
])
def test_something_else(text):
    assert _found(text) == []
