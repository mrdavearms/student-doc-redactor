"""
Rule 42 for the one label a person types: a custom role must not carry a name,
in any of the ways people write one (faults 9 and A of the December review).
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

from types import SimpleNamespace

import pytest

from pseudonym_map import DEFAULT_ROLE, ROLE_LABELS, PseudonymMap
from src.core.text_deidentifier import labels_carrying_names


def _map(student, parents=(), family=()):
    pmap = PseudonymMap(student, parent_names=list(parents), family_names=list(family))
    pmap.register_person("Dana Fenwick")
    return pmap


@pytest.mark.parametrize("student, role", [
    # Nicknames detection leaves out because they are ordinary words.
    ("William Quill", "Bill's mum"), ("William Quill", "Will's aunt"),
    ("William Quill", "Willie's mum"), ("William Quill", "Quills' neighbour"),
    ("William Quill", "WILLS MUM"), ("William Quill", "billy aide"),
    ("Bill Quill", "William's mum"), ("Bill Quill", "Liam's mum"),
    # No apostrophe, plurals and diminutives.
    ("Mei Li", "Meis mum"), ("Mei Li", "Lis mum"), ("Mei Li", "Mei-Lis aunt"),
    ("Billy Bob", "Billys mum"), ("Billy Bob", "Billies mum"),
    ("Billy Bob", "BILLYS MUM"), ("Sean O'Brien", "OBriens mum"),
    ("Sean O’Brien", "Obrien carer"), ("Zoë Quill", "Zoes mum"),
    ("Tom Quillfeather", "Quillfeathery aide"),
    # Initials.
    ("Billy Bob", "BB aide"), ("Billy Bob", "Mum of B B"), ("Billy Bob", "Aide for BBs"),
])
def test_a_role_holding_a_known_name_is_refused(student, role):
    pmap = _map(student)
    assert pmap.sanitise_custom_role(role) is None
    assert pmap.assign_role("Dana Fenwick", "other", role) == "[Other person]"


def test_the_names_of_everyone_known_count_not_only_the_student():
    pmap = _map("Billy Bob", parents=["Kate O'Brien"], family=["Mei Li"])
    for role in ("OBriens mum", "Kates friend", "Lis aunt", "KO aide", "Danas boss", "Fenwicks"):
        assert pmap.sanitise_custom_role(role) is None, role


@pytest.mark.parametrize("role", [
    "Zoe's mum", "zoe's mum", "Mum of Zoe", "mum of zoe", "Grace's mum", "Hannah"])
def test_a_name_nobody_told_the_app_about_is_refused(role):
    pmap = _map("Billy Bob")
    assert pmap.assign_role("Dana Fenwick", "other", role) == "[Other person]"


@pytest.mark.parametrize("role", [
    "Speech pathologist", "speech pathologist", "GP", "OT", "NDIS planner", "Mum", "Dad",
    "Aunt", "Uncle", "Nan", "Pop", "Child's aunt", "Step-father", "Occupational therapist",
    "Paediatrician", "Year level coordinator", "Assistant principal", "Family friend",
    "Social worker", "Foster carer", "School psychologist", "Education support officer",
    "Bus driver", "Music teacher", "Orthoptist", "Audiologist"])
def test_ordinary_roles_are_still_accepted(role):
    pmap = _map("Billy Bob")
    wanted = role[0].upper() + role[1:]
    assert pmap.assign_role("Dana Fenwick", "other", role) == f"[{wanted}]"


def test_a_longer_ordinary_word_is_not_a_name():
    """'Annual' starts with Ann, 'Pathologist' with Pat."""
    assert _map("Ann Smith").sanitise_custom_role("Annual reviewer") == "Annual reviewer"
    assert _map("Patricia Quill").sanitise_custom_role("Speech pathologist") == "Speech pathologist"


# ── Verification does not trust the sanitiser ───────────────────────────

@pytest.mark.parametrize("label, selected", [
    ("Meis mum", ["Mei Li"]), ("BILLYS aide", ["Billy Bob"]), ("OBriens mum", ["O'Brien"]),
    ("Friend of Mei", ["Mei"]), ("Lis mum", ["Li"])])
def test_a_label_holding_a_selected_name_is_reported(label, selected):
    assert labels_carrying_names([label], selected) == [label]


def test_an_innocent_label_is_not_reported():
    names = ["Ann Smith", "Pat", "Ms Fenwick", "Kim Art"]
    assert labels_carrying_names(
        ["Annual reviewer", "Speech pathologist", "Mum of the child"], names) == []


def _bypass(monkeypatch, label):
    import src.core.pseudonym_map as pm
    monkeypatch.setattr(pm.PseudonymMap, "sanitise_custom_role", lambda self, text: label)
    monkeypatch.setattr(pm, "has_unknown_word", lambda text: False)


def test_a_label_with_a_name_in_it_quarantines_the_document(tmp_path, monkeypatch):
    from tests.deid_helpers import person, pdf, run
    _bypass(monkeypatch, "Meis mum")
    doc = pdf(tmp_path / "report.pdf", ["Mei Li came. Dana Fenwick rang."])
    results = run(tmp_path, {doc: [person("Mei Li", "Student name"), person("Dana Fenwick")]},
                  student="Mei Li", person_roles={"Dana Fenwick": "other"},
                  person_custom_labels={"Dana Fenwick": "Meis mum"})
    r = results.document_results[0]
    assert r.success is False and r.output_path is None and r.quarantine_path
    assert any("Meis mum" in f for f in r.verification_failures)
    assert "Meis" not in results.log_content


def test_paste_reports_a_label_with_a_name_in_it(monkeypatch):
    from src.core.pseudonym_map import PseudonymMap as ServiceMap
    from src.services.text_cleanup_service import deidentify_paste
    _bypass(monkeypatch, "Meis mum")
    pmap = ServiceMap("Mei Li")
    pmap.register_person("Dana Fenwick")
    pmap.assign_role("Dana Fenwick", "other", "Meis mum")
    chosen = [SimpleNamespace(text="Mei Li", category="Student name"),
              SimpleNamespace(text="Dana Fenwick", category="Person name (NER)")]
    _, _, leftovers = deidentify_paste("Mei Li came. Dana Fenwick rang.", chosen, pmap)
    assert leftovers


# ── "Not a person, ignore" ──────────────────────────────────────────────

def _ignore(tmp_path, texts, ignored, line):
    from tests.deid_helpers import person, pdf, run
    doc = pdf(tmp_path / "report.pdf", [line])
    results = run(tmp_path, {doc: [person(t) for t in texts]}, student="Mei Li",
                  ignored_people=ignored)
    r = results.document_results[0]
    assert r.success, r.verification_failures
    return r.output_path.read_text(), results.key_file_path.read_text()


def test_ignoring_a_person_ignores_the_parts_of_the_name(tmp_path):
    out, key = _ignore(tmp_path, ["Anna Baker", "Anna", "Baker", "Ms Baker", "A. Baker"],
                       ["Anna Baker"], "Anna Baker spoke. Anna and Ms Baker left. A. Baker wrote.")
    assert "Other person" not in out and "Other person" not in key
    assert "Anna" not in key and "Baker" not in key
    # The teacher ticked the text for removal, so it still goes.
    assert "Anna" not in out and "Baker" not in out and "[name]" in out


def test_a_part_shared_with_someone_who_is_not_ignored_stays_theirs(tmp_path):
    out, key = _ignore(tmp_path, ["Anna", "Baker", "Anna Baker", "Tom Baker"],
                       ["Anna Baker"], "Anna Baker spoke. Tom Baker left. Baker wrote.")
    assert "[name] spoke. [Other person] left. [Other person] wrote." in " ".join(out.split())
    assert "Tom Baker" in key and "Anna" not in key
