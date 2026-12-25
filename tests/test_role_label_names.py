"""
Rule 42 for the one label a person types: a custom role must not carry a name,
in any of the ways people write one (faults 9 and A of the December review).
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

from types import SimpleNamespace

import pytest

from pseudonym_map import DEFAULT_ROLE, ROLE_LABELS, PseudonymMap
from role_labels import labels_carrying_names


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


# ── Names that are also ordinary words (security review) ────────────────

@pytest.mark.parametrize("role", [
    "Grace mum", "Lee aide", "Smith neighbour", "Young carer", "Hazel aunt", "Ruby mum",
    "Mum of Daisy", "Frank driver", "Mark teacher", "Faith nurse", "Hope aide", "Bill helper",
    "Will uncle", "Rose nan", "Baker family", "Dean coach", "Foster aide", "Aide of Foster",
    "An mum", "Lo aide", "Mum of My"])
def test_a_name_that_is_also_an_ordinary_word_is_refused(role):
    for text in (role, role.lower()):
        assert _map("Billy Bob").assign_role("Dana Fenwick", "other", text) == "[Other person]"


def test_no_role_word_is_a_known_given_name():
    """The vocabulary itself must not let a name through."""
    from common_words import _ADDITIONS
    from nickname_map import NICKNAME_MAP
    from role_labels import ROLE_WORDS
    names = set(NICKNAME_MAP) | {n for nicks in NICKNAME_MAP.values() for n in nicks}
    assert not ROLE_WORDS & (names | set(_ADDITIONS.split()))


def test_an_ignored_name_cannot_come_back_as_a_role():
    from pseudonym_map import IgnoredPeople
    pmap = _map("Billy Bob")
    pmap.ignored = IgnoredPeople(["Anna Baker", "Speech Pathologist"])
    for role in ("Anna's mum", "Annas aide", "Bakers aunt", "AB aide", "Baker"):
        assert pmap.sanitise_custom_role(role) is None, role
    # Marked "not a person" because it is a job, so it names nobody.
    assert pmap.sanitise_custom_role("Speech pathologist") == "Speech pathologist"


def _two_documents(tmp_path, monkeypatch, label, student="Zorro Quill", **kw):
    """Mei Li is only in the first document, Dana's label only in the second."""
    from tests.deid_helpers import person, pdf, run
    _bypass(monkeypatch, label)
    first = pdf(tmp_path / "a.pdf", ["Mei Li came to class."])
    second = pdf(tmp_path / "b.pdf", ["Dana Fenwick rang today."])
    third = pdf(tmp_path / "c.pdf", ["Omar Tennyson rang today."])
    return run(tmp_path, {first: [person("Mei Li")], second: [person("Dana Fenwick")],
                          third: [person("Omar Tennyson")]},
               student=student, person_roles={"Dana Fenwick": "other"},
               person_custom_labels={"Dana Fenwick": label}, **kw)


@pytest.mark.parametrize("label, kw", [
    ("Meis mum", {}),                                     # selected in another document
    ("Quills aide", {}),                                  # the student, never selected
    ("Tilleys aunt", {"parent_names": ["Ambrose Tilley"]}),
    ("Orlas aunt", {"family_names": ["Orla Vance"]}),
    ("Hughs aunt", {"ignored_people": ["Hugh Marlow"]}),
    ("Priya Sharma", {}),                                 # nobody the app was told about
])
def test_a_label_naming_anyone_in_the_run_sets_its_document_aside(
        tmp_path, monkeypatch, label, kw):
    results = _two_documents(tmp_path, monkeypatch, label, **kw)
    first, second, third = results.document_results
    assert second.success is False and second.quarantine_path and second.output_path is None
    assert first.success and third.success
    assert label not in results.log_content and "[name]" in results.log_content


def test_an_innocent_label_sets_nothing_aside(tmp_path, monkeypatch):
    results = _two_documents(tmp_path, monkeypatch, "Speech pathologist",
                             ignored_people=["Speech Pathologist"])
    assert all(r.success for r in results.document_results)
    assert "[Speech pathologist]" in results.log_content


# ── Names holding a role word (security review) ─────────────────────────

@pytest.mark.parametrize("role", ["Nana's carer", "Nanas carer", "Son tutor", "Mensah aide"])
def test_a_name_with_a_role_word_in_it_counts_whole(role):
    found = _map("Zorro Quill")
    found.register_person("Nana Mensah")
    found.register_person("Son Nguyen")
    from pseudonym_map import IgnoredPeople
    ignored = _map("Zorro Quill")
    ignored.ignored = IgnoredPeople(["Nana Mensah", "Son Nguyen"])
    for pmap in (found, ignored):
        assert pmap.sanitise_custom_role(role) is None
        assert pmap.assign_role("Dana Fenwick", "other", role).startswith("[Other person")


@pytest.mark.parametrize("role", ["Nana's carer", "Son tutor", "Mensah aide"])
@pytest.mark.parametrize("how", ["selected", "found", "ignored"])
def test_and_is_flagged_if_the_first_check_is_bypassed(monkeypatch, role, how):
    from src.core.pseudonym_map import IgnoredPeople, PseudonymMap as ServiceMap
    from src.services.label_check import labels_naming_someone
    _bypass(monkeypatch, role)
    names = ["Nana Mensah", "Son Nguyen"]
    pmap = ServiceMap("Zorro Quill")
    pmap.register_person("Dana Fenwick")
    if how == "found":
        for name in names:
            pmap.register_person(name)
    if how == "ignored":
        pmap.ignored = IgnoredPeople(names)
    pmap.assign_role("Dana Fenwick", "other", role)
    assert labels_naming_someone(pmap, names if how == "selected" else []) == [role]


def test_a_job_found_as_a_person_does_not_block_that_role():
    from src.core.pseudonym_map import PseudonymMap as ServiceMap
    from src.services.label_check import labels_naming_someone
    pmap = ServiceMap("Zorro Quill")
    pmap.register_person("Speech Pathologist")
    pmap.register_person("Dana Fenwick")
    assert pmap.assign_role("Dana Fenwick", "other", "Speech pathologist") == "[Speech pathologist]"
    assert labels_naming_someone(pmap, ["Speech Pathologist"]) == []
