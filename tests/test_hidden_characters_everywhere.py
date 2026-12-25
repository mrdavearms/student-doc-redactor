"""
Every hidden character, at every place in a name, through the real run.

Four separate faults in a row came from the ORDER in which characters are
removed, folded and compared. This puts each character everywhere, so the next
one fails here.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

import re
import unicodedata
from types import SimpleNamespace

import pytest

from src.core.pseudonym_map import PseudonymMap
from src.core.text_deidentifier import deidentify_text, verify_deidentified
from src.services.text_cleanup_service import blackout, deidentify_paste
from tests.deid_helpers import pdf, person, run

HIDDEN = ([chr(c) for c in range(0x200b, 0x2010)] + [chr(c) for c in range(0x202a, 0x202f)]
          + [chr(c) for c in range(0x2060, 0x2065)] + [chr(c) for c in range(0x2066, 0x2070)]
          + ["\u034f", "\u061c", "\u180e", "\ufe00", "\ufe0f", "\ufeff", "\u00ad"])
# A word split over two lines, with something hidden before or after the break.
BREAKS = ["\u00ad\n", "\u00ad \n "] + [
    form for h in ("\u2060", "\u200e", "\ufeff", "\u200b")
    for form in (f"\u00ad{h}\n", f"\u00ad\n{h}", f"{h}\u00ad\n", f"\u00ad{h}\n{h}\u00ad")]
NAMES = ["Quillfeather", "Zorro Quill", "Smith-Jones", "Li", "Young", "José", "O'Brien"]
# The same name as a document may spell it.
SPELT = {"O'Brien": ["O'Brien"] + [f"O{c}Brien" for c in "\u2019\u02bc\u02bb\u00b4\u2032`\uff07"],
         "José": ["José", "Jose\u0301"]}


def _variants(name):
    for spelt in SPELT.get(name, [name]):
        for hidden in HIDDEN + BREAKS:
            for at in range(len(spelt) + 1):
                # A line break cannot come between a letter and its accent.
                if "\n" in hidden and unicodedata.combining(spelt[at:at + 1] or " "):
                    continue
                yield spelt[:at] + hidden + spelt[at:]


def _as_read(text):
    """What a person sees, worked out here and not by the code under test."""
    text = "".join(c for c in text if c == "\u00ad" or not (
        unicodedata.category(c) == "Cf" or "\ufe00" <= c <= "\ufe0f" or c == "\u034f"))
    text = re.sub("\u00ad\\s*", "", text)
    text = re.sub("[\u2018\u2019\u02bc\u02bb\u00b4\u2032`\uff07]", "'", text)
    return unicodedata.normalize("NFC", text)


def _check(output, name, count):
    lines = _as_read(output).lower()
    for word in re.split(r"[ -]", name.lower()):
        assert not re.search(rf"(?<![a-z]){re.escape(word)}(?![a-z])", lines), (
            word, [ascii(l) for l in output.splitlines() if word in _as_read(l).lower()][:3])
    return count


@pytest.mark.parametrize("name", NAMES)
def test_the_real_run_leaves_none_readable(tmp_path, name):
    variants = list(_variants(name))
    text = "\n".join(f"Seen {i}: {v}, today." for i, v in enumerate(variants))
    doc = pdf(tmp_path / "report.pdf", ["x"])
    r = run(tmp_path, {doc: [person(name, "Student name")]}, student=name,
            text_data={"pages": {1: {"text": text}}, "ocr_pages": [1]}).document_results[0]
    assert r.success, r.verification_failures
    output = r.output_path.read_text()
    _check(output, name, None)
    assert output.count("[Student]") - 1 == len(variants) == r.items_replaced


@pytest.mark.parametrize("name", NAMES)
def test_pasted_text_too(name):
    variants = list(_variants(name))
    text = "\n".join(f"Seen {i}: {v}, today." for i, v in enumerate(variants))
    chosen = [SimpleNamespace(text=name, category="Student name")]
    for cleaned, count, leftovers in (
            blackout(text, chosen), deidentify_paste(text, chosen, PseudonymMap(name))):
        assert count == len(variants) and leftovers == []
        _check(cleaned, name, None)


@pytest.mark.parametrize("name", NAMES)
def test_the_check_alone_sees_every_one(name):
    """On text nothing was replaced in: it must not lean on the replacer."""
    missed = [ascii(v) for v in _variants(name)
              if verify_deidentified(f"Seen {v}, today.", [name]) != [name]]
    assert missed == []


@pytest.mark.parametrize("name", NAMES)
def test_the_character_in_the_selected_name_instead(name):
    missed = []
    for variant in _variants(name):
        chosen = [SimpleNamespace(text=variant, category="Student name")]
        out, _ = deidentify_text(f"Seen {name}, today.", chosen, PseudonymMap(name))
        if name in out or verify_deidentified(f"Seen {name}, today.", [variant]) != [variant]:
            missed.append(ascii(variant))
    assert missed == []


@pytest.mark.parametrize("hidden", HIDDEN)
def test_a_hidden_character_in_a_file_name(hidden):
    from src.core.filename_pii import strip_names_from_filename
    assert strip_names_from_filename(f"Qui{hidden}ll report", "Zorro Quill") == "report"


@pytest.mark.parametrize("run_of", ["\u00ad", "\u200b", "\u00ad\u2060", "\u00ad\n", "a\u00ad \u2060", "\u00b4\u00ad"])
def test_long_runs_of_hidden_characters_do_not_hang(run_of):
    """The patterns above nest, which can take forever if they may retry."""
    import subprocess
    code = (f"import sys; sys.path[:0] = ['src/core', '.']\n"
            f"from document_text import normalise, name_text\n"
            f"from src.core.text_deidentifier import verify_deidentified\n"
            f"text = 'O' + {run_of!r} * 5000 + '1'\n"
            f"normalise(text); name_text(text); verify_deidentified(text, ['Quill'])")
    root = os.path.join(os.path.dirname(__file__), '..')
    subprocess.run([sys.executable, "-c", code], cwd=root, timeout=20, check=True)


# ── File names ──────────────────────────────────────────────────────────

ONE_LINE = [h for h in HIDDEN + BREAKS if "\n" not in h] + ["\u200b\u00ad"]


def _strip(stem, **names):
    from src.core.filename_pii import strip_names_from_filename
    return strip_names_from_filename(stem, names.pop("student", ""), **names)


@pytest.mark.parametrize("name", NAMES)
def test_every_place_in_a_file_name(name):
    left = []
    for hidden in ONE_LINE:
        if " " in hidden:
            continue
        for at in range(len(name) + 1):
            for stem in (f"report {name[:at]}{hidden}{name[at:]} plan",
                         f"{name[:at]}{hidden}{name[at:]}_report plan"):
                if _strip(stem, student=name) != "report plan":
                    left.append(ascii((stem, _strip(stem, student=name))))
    assert left == []


@pytest.mark.parametrize("hidden", HIDDEN)
def test_a_hidden_character_that_stands_for_a_space(hidden):
    assert _strip(f"quill{hidden}report", student="Zorro Quill") == "report"
    assert _strip(f"Li{hidden}Report", student="Mei Li") == "Report"
    assert _strip(f"report{hidden}zorro{hidden}quill{hidden}plan", student="Zorro Quill") == "reportplan"


def test_a_real_space_after_a_soft_hyphen_stays():
    assert _strip("report\u00ad quill", student="Zorro Quill") == "report"
    assert _strip("term\u00ad report", student="Zorro Quill") == "term report"


@pytest.mark.parametrize("hidden", HIDDEN)
def test_the_character_in_an_entered_name(hidden):
    for at in range(len("Quill") + 1):
        name = f"{'Quill'[:at]}{hidden}{'Quill'[at:]}"
        assert _strip("report quill", student=f"Zorro {name}") == "report"
        assert _strip("report quill", parent_names=[name]) == "report"
        assert _strip("report quill", organisation_names=[f"{name} Centre"]) == "report"
        assert _strip("report quill", exact=[name]) == "report"
    assert _strip("report zorro quill", student=f"Zorro{hidden}Quill") == "report"
    from src.core.filename_pii import strip_pii_from_filename
    assert strip_pii_from_filename("report quill", [f"Qui{hidden}ll"]) == "report"


def test_taking_one_name_out_does_not_make_another():
    assert "quill" not in _strip("quZorroill report", student="Quill", exact=["Zorro"]).lower()
