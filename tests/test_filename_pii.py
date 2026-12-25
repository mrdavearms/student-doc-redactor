"""
Names in OUTPUT FILE NAMES (rules 7, 18 and 46).

The redact service stripped a parent's full name only, so "Sarah meeting
notes.pdf" kept "Sarah", and anything under three characters was skipped, so
"Li report.pdf" kept "Li".
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

import unicodedata

import fitz
import pytest

from src.core.filename_pii import strip_names_from_filename
from src.services.redaction_service import RedactionRequest, RedactionService


class TestStripNames:

    @pytest.mark.parametrize("stem, people, expected", [
        ("Sarah meeting notes", dict(student_name="Billy Bob", parent_names=["Sarah Williams"]),
         "meeting notes"),
        ("Williams contact form", dict(student_name="Billy Bob", family_names=["Sarah Williams"]),
         "contact form"),
        ("Li report", dict(student_name="Mei Li"), "report"),
        ("Li's report", dict(student_name="Mei Li"), "report"),
        ("Jo_Ng_report", dict(student_name="Mei Li", parent_names=["Jo Ng"]), "report"),
        ("Billy Williams custody letter",
         dict(student_name="Billy Bob", parent_names=["Sarah Williams"]), "custody letter"),
        ("Joe Bloggs plan", dict(student_name="Joseph Bloggs"), "plan"),   # nickname
        ("Jones assessment", dict(student_name="Ana Smith-Jones"), "assessment"),
        ("Smith assessment", dict(student_name="Billy Bob", parent_names=["Smith, John"]), "assessment"),
        ("Greenwood PS assessment",
         dict(student_name="Billy Bob", organisation_names=["Greenwood PS"]), "assessment"),
    ])
    def test_every_name_goes(self, stem, people, expected):
        assert strip_names_from_filename(stem, **people) == expected

    def test_a_two_letter_surname_leaves_the_ordinary_word(self):
        assert strip_names_from_filename("to do list", "Anh Do") == "to do list"
        assert strip_names_from_filename("Do report", "Anh Do") == "report"

    def test_two_letter_names_are_whole_words_only(self):
        assert strip_names_from_filename("Literacy Links", "Mei Li") == "Literacy Links"

    def test_longer_names_stay_case_insensitive(self):
        """Rule 7a's stated exception: a file name holds no prose."""
        assert strip_names_from_filename("young william report", "William Young") == "report"
        assert strip_names_from_filename(
            "sarah notes", "Billy Bob", parent_names=["Sarah Williams"]) == "notes"

    def test_curly_apostrophe_is_the_same_name(self):
        for typed in ("Pat O'Brien", "Pat O\u2019Brien"):
            for stem in ("O'Brien report", "O\u2019Brien report", "O\u2019Brien\u2019s report"):
                assert strip_names_from_filename(stem, typed) == "report"

    def test_decomposed_accents_are_the_same_name(self):
        """macOS can hand back a file name with the accent stored separately."""
        stem = unicodedata.normalize("NFD", "Zoë report")
        assert strip_names_from_filename(stem, "Zoë Bob") == "report"

    def test_blank_and_missing_names_are_harmless(self):
        assert strip_names_from_filename("AA report", "", ["", " "], [], [""]) == "AA report"

    def test_nothing_left_becomes_document(self):
        assert strip_names_from_filename("Mei Li", "Mei Li") == "document"


class TestNamesAsPeopleReallyTypeThem:

    @pytest.mark.parametrize("stem, student, expected", [
        # Capitals
        ("LI_Mei_Report", "Mei Li", "Report"),
        ("LI, Mei Report", "Mei Li", "Report"),
        ("NG Jo report", "Jo Ng", "report"),
        ("DO report", "Anh Do", "report"),
        # Joined to other words and numbers
        ("BillyBob2025", "Billy Bob", "2025"),
        ("billybob2025 plan", "Billy Bob", "2025 plan"),
        ("Billy2025 plan", "Billy Bob", "2025 plan"),
        ("2025Bob plan", "Billy Bob", "2025 plan"),
        ("MeiLi Report", "Mei Li", "Report"),
        ("LiMei Report", "Mei Li", "Report"),
        ("Li2025 Report", "Mei Li", "2025 Report"),
        ("IEPBilly final", "Billy Bob", "IEP final"),
        ("BILLYReport final", "Billy Bob", "Report final"),
        ("SmithJones report", "Ana Smith-Jones", "report"),
        ("Plan.Billy.2025", "Billy Bob", "Plan..2025"),
        # Accents, either way round
        ("Zoe Report", "Zo\u00eb Bobbin", "Report"),
        ("Zo\u00eb Report", "Zoe Bobbin", "Report"),
        ("Do report", "Anh \u0110\u1ed7", "report"),
        ("\uff22illy report", "Billy Bob", "report"),
        # Apostrophes, hyphens and possessives
        ("OBrien report", "Pat O'Brien", "report"),
        ("O_Brien report", "Pat O'Brien", "report"),
        ("O`Brien report", "Pat O'Brien", "report"),
        ("O\u02bcBrien report", "Pat O'Brien", "report"),
        ("Anna\u2010Lee report", "Anna-Lee Bobbin", "report"),
        ("Billys report", "Billy Bob", "report"),
        ("OBriens report", "Pat O'Brien", "report"),
    ])
    def test_it_goes(self, stem, student, expected):
        assert strip_names_from_filename(stem, student) == expected

    def test_a_parents_name_joined_up(self):
        assert strip_names_from_filename(
            "WilliamsSarah report", "Billy Bob", ["Sarah Williams"]) == "report"

    @pytest.mark.parametrize("stem, student", [
        ("Williamstown campus", "Sarah Williams"),
        ("to do list", "Anh Do"),
        ("Artwork folder", "Art Bobbin"),
        ("Bobbin lace unit", "Billy Bob"),
        ("Annual planning", "Ann Bobbin"),
        ("Marks for term 1", "Mark Bobbin"),        # marks is a word
        ("DoNotShare notes", "Anh Do"),             # two letters: whole words only
        ("ALIGN LITERACY", "Mei Li"),
        ("Reading plan", "Grace Read"),
        ("another plan", "An Other"),               # joined, it is a word
        ("Caf\u00e9 na\u00efve plan", "Billy Bob"),   # accents elsewhere stay
    ])
    def test_ordinary_words_stay(self, stem, student):
        assert strip_names_from_filename(stem, student) == stem


@pytest.mark.parametrize("filename, student, parents, gone", [
    ("Sarah meeting notes.pdf", "Billy Bob", ["Sarah Williams"], ["Sarah"]),
    ("Li report.pdf", "Mei Li", [], ["Li"]),
    ("Billy Williams custody letter.pdf", "Billy Bob", ["Sarah Williams"], ["Billy", "Williams"]),
])
def test_the_redact_service_uses_it(tmp_path, filename, student, parents, gone):
    src = tmp_path / filename
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "Nothing here.")
    doc.save(str(src))
    doc.close()
    results = RedactionService().execute(RedactionRequest(
        folder_path=tmp_path, student_name=student, documents=[src],
        detected_pii={src: {"matches": [], "text_data": {}}},
        user_selections={}, parent_names=parents,
    ))
    name = results.document_results[0].output_path.name
    assert name.endswith("_redacted.pdf")
    for word in gone:
        assert word not in name
