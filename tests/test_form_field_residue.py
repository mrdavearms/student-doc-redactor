"""
Names kept in PDF form fields (rule 17).

A field's value is not page text, so neither the render check nor the image
check sees it once the box is hidden, blank or the wrong one was deleted.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

import fitz
import pytest

import form_fields
from redactor import PDFRedactor, RedactionItem

NAME = "Billy Bloggs"


def _form(path, fields, edit=None):
    """fields: (field name, value) pairs. edit(doc, widget xrefs) before saving."""
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Report on progress")
    for i, (name, value) in enumerate(fields):
        w = fitz.Widget()
        w.field_name, w.field_value = name, value
        w.field_type, w.text_fontsize = fitz.PDF_WIDGET_TYPE_TEXT, 14
        w.rect = fitz.Rect(72, 100 + 40 * i, 400, 125 + 40 * i)
        page.add_widget(w)
    if edit:
        edit(doc, [w.xref for w in page.widgets()])
    doc.save(str(path))
    doc.close()


def _redact(tmp_path, texts=(NAME,)):
    """(widget values left, raw file bytes) once redaction and the check pass."""
    out = tmp_path / "out.pdf"
    ok, msg = PDFRedactor().redact_pdf(
        tmp_path / "in.pdf", out, [RedactionItem(page_num=1, text=t) for t in texts])
    assert ok, msg
    assert PDFRedactor().verify_no_hidden_residue(out, list(texts)) == (True, [])
    with fitz.open(str(out)) as doc:
        return ([w.field_value for w in doc[0].widgets()],
                doc.tobytes(expand=255, deflate=False, ascii=True))


def _verify(path, texts=(NAME,)):
    return PDFRedactor().verify_no_hidden_residue(path, list(texts))


def test_the_right_one_of_two_fields_with_one_name_goes(tmp_path):
    _form(tmp_path / "in.pdf", [("A", "hello there"), ("B", NAME)],
          lambda doc, w: doc.xref_set_key(w[1], "T", "(A)"))
    values, raw = _redact(tmp_path)
    assert values == ["hello there"]
    assert b"Bloggs" not in raw


@pytest.mark.parametrize("value, selected", [
    ("Pat O\u2019Brien", "Pat O'Brien"),
    ("Pat O'Brien", "Pat O\u2019Brien"),
    ("Billy  Bloggs", NAME),
    ("Billy\nBloggs", NAME),
    ("Billy_Bloggs", NAME),
    ("BILLY BLOGGS's file", NAME),
    ("Zo\u00eb Bloggs", "Zoe\u0308 Bloggs"),
])
def test_every_written_form_of_the_value_goes(tmp_path, value, selected):
    _form(tmp_path / "in.pdf", [("Parent", "x"), ("Score", "85")],
          lambda doc, w: doc.xref_set_key(w[0], "V", fitz.get_pdf_str(value)))
    assert _redact(tmp_path, [selected])[0] == ["85"]


def test_whole_words_only(tmp_path):
    _form(tmp_path / "in.pdf", [("A", "Joelle, major"), ("B", "joe")])
    assert _redact(tmp_path, ["Joe"])[0] == ["Joelle, major"]


class TestTheDeleteCallFails:

    def _refuse(self, *a, **k):
        raise AttributeError("_annot")

    def test_a_widget_that_will_not_go_fails_the_document(self, tmp_path, monkeypatch):
        _form(tmp_path / "in.pdf", [("A", NAME)])
        monkeypatch.setattr(fitz.Page, "delete_annot", self._refuse)
        out = tmp_path / "out.pdf"
        ok, msg = PDFRedactor().redact_pdf(
            tmp_path / "in.pdf", out, [RedactionItem(page_num=1, text=NAME)])
        assert not ok
        assert "form field on page 1" in msg
        assert "Bloggs" not in msg
        assert not out.exists()

    def test_the_second_way_is_tried(self, tmp_path, monkeypatch):
        _form(tmp_path / "in.pdf", [("A", NAME), ("B", "85")])
        real, calls = fitz.Page.delete_annot, []

        def refuse_once(page, annot):
            calls.append(1)
            if len(calls) == 1:
                raise AttributeError("_annot")
            return real(page, annot)
        monkeypatch.setattr(fitz.Page, "delete_annot", refuse_once)
        assert _redact(tmp_path)[0] == ["85"]


def _orphan(doc, w):
    """A field the form lists but no page shows."""
    x = doc.get_new_xref()
    doc.update_object(x, f"<</FT/Tx/T(Old)/V({NAME})>>")
    doc.xref_set_key(doc.pdf_catalog(), "AcroForm/Fields", f"[{w[0]} 0 R {x} 0 R]")


def _grandparent(doc, w):
    top, mid = doc.get_new_xref(), doc.get_new_xref()
    doc.update_object(top, f"<</T(top)/FT/Tx/V({NAME})/Kids[{mid} 0 R]>>")
    doc.update_object(mid, f"<</T(mid)/Parent {top} 0 R/Kids[{w[0]} 0 R]>>")
    doc.xref_set_key(w[0], "Parent", f"{mid} 0 R")
    doc.xref_set_key(w[0], "V", "null")
    doc.xref_set_key(doc.pdf_catalog(), "AcroForm/Fields", f"[{top} 0 R]")


def _indirect_value(doc, w):
    x = doc.get_new_xref()
    doc.update_object(x, f"({NAME})")
    doc.xref_set_key(w[0], "V", f"{x} 0 R")


def _stream_value(doc, w):
    x = doc.get_new_xref()
    doc.update_object(x, "<<>>")
    doc.update_stream(x, b"<p>Billy <b>Bloggs</b></p>", new=True)
    doc.xref_set_key(w[0], "RV", f"{x} 0 R")


def _appearance_only(doc, w):
    ap = int(doc.xref_get_key(w[0], "AP/N")[1].split()[0])
    doc.update_stream(ap, b"/Tx BMC BT /Helv 14 Tf 0 4 Td [(Bil)20(ly)-300(Blog)-15(gs)]TJ ET EMC")


HIDING = {
    "default value": lambda doc, w: doc.xref_set_key(w[0], "DV", f"({NAME})"),
    "hidden box": lambda doc, w: (doc.xref_set_key(w[0], "V", f"({NAME})"),
                                  doc.xref_set_key(w[0], "F", "2")),
    "list of choices": lambda doc, w: doc.xref_set_key(
        w[0], "Opt", f"[(Red)[(z)({NAME})]]"),
    "choice picked by name": lambda doc, w: doc.xref_set_key(w[0], "V", "/Billy#20Bloggs"),
    "tooltip": lambda doc, w: doc.xref_set_key(w[0], "TU", f"({NAME})"),
    "field name": lambda doc, w: doc.xref_set_key(w[0], "T", "(Billy_Bloggs)"),
    "field on no page": _orphan,
    "grandparent field": _grandparent,
    "value stored apart": _indirect_value,
    "rich text": _stream_value,
    "appearance only": _appearance_only,
}


@pytest.mark.parametrize("where", HIDING)
def test_removed_and_checked_wherever_it_is(tmp_path, where):
    _form(tmp_path / "in.pdf", [("A", "x"), ("Score", "85")], HIDING[where])
    # The check must see it before redaction, or passing afterwards is empty.
    clean, failures = _verify(tmp_path / "in.pdf")
    assert not clean
    assert any(f.startswith("Form field (text)") for f in failures)
    assert not any("Bloggs" in f for f in failures)

    values, raw = _redact(tmp_path)
    assert "85" in values
    assert b"Billy Bloggs" not in raw and b"Billy_Bloggs" not in raw
    assert (NAME.encode("utf-16-be").hex().encode() not in raw.lower())


@pytest.mark.parametrize("indirect", [False, True])
def test_xfa_copy_of_the_form_is_stripped(tmp_path, indirect):
    def add(doc, w):
        x = doc.get_new_xref()
        doc.update_object(x, "<<>>")
        doc.update_stream(x, f"<data><n>{NAME}</n></data>".encode(), new=True)
        body = f"<</Fields[{w[0]} 0 R]/XFA[(datasets) {x} 0 R]>>"
        if indirect:
            form = doc.get_new_xref()
            doc.update_object(form, body)
            body = f"{form} 0 R"
        doc.xref_set_key(doc.pdf_catalog(), "AcroForm", body)
    _form(tmp_path / "in.pdf", [("Score", "85")], add)
    assert "Form data (XFA) still present" in _verify(tmp_path / "in.pdf")[1]
    values, raw = _redact(tmp_path)
    assert values == ["85"]
    assert b"Bloggs" not in raw


def test_a_form_with_nothing_selected_in_it_is_left_alone(tmp_path):
    _form(tmp_path / "in.pdf", [("Student", "Someone Else"), ("Score", "85")])
    assert _redact(tmp_path)[0] == ["Someone Else", "85"]


def test_strings_are_read_in_every_pdf_spelling():
    read = form_fields._strings
    with fitz.open() as doc:
        assert read(doc, "array", r"[(a \(b\) c)(\117\047Brien)<FEFF005A00EB>]") == [
            "a (b) c", "O'Brien", "Z\u00eb"]
        # The same byte is a different quote in the two encodings: try both.
        assert "O\u2019Brien" in read(doc, "array", r"[(O\220Brien)]")
        assert "O\u2019Brien" in read(doc, "array", r"[(O\222Brien)]")
        assert "O\u2019Brien" in read(doc, "string", "O\u2122Brien")
        assert read(doc, "array", "[<EFBBBF5AC3AB>]") == ["Z\u00eb"]
        assert read(doc, "array", "[<FEFF001B0065006E001B005A00EB>]") == ["Z\u00eb"]
        # Outside Latin-1 altogether.
        assert read(doc, "array", r"[(\225ukasz)]")[0] == "\u0141ukasz"


def _stream(doc, body, header="<<>>"):
    x = doc.get_new_xref()
    doc.update_object(x, header)
    doc.update_stream(x, body, new=True)
    return x


def _nested(doc, w):
    """The name is drawn by a form inside a form, which also refers back."""
    outer = int(doc.xref_get_key(w[0], "AP/N")[1].split()[0])
    font = "/Font<</F<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>>>"
    head = "<</Type/XObject/Subtype/Form/BBox[0 0 300 20]/Resources<<%s>>>>"
    inner = _stream(doc, f"BT /F 12 Tf 0 4 Td ({NAME}) Tj ET /O Do".encode(),
                    head % f"{font}/XObject<</O {outer} 0 R>>")
    middle = _stream(doc, b"/I Do", head % f"/XObject<</I {inner} 0 R>>")
    doc.xref_set_key(outer, "Resources", f"<</XObject<</M {middle} 0 R>>>>")
    doc.update_stream(outer, b"/M Do")


HIDING_MORE = {
    "any stream value, raw": lambda doc, w: doc.xref_set_key(
        w[0], "V", f"{_stream(doc, b'a < b ' + NAME.encode() + b' > c')} 0 R"),
    "rich text string": lambda doc, w: doc.xref_set_key(
        w[0], "RV", "(<p>Bil<b>ly</b> Bloggs</p>)"),
    "rich text split by tags": lambda doc, w: doc.xref_set_key(
        w[0], "RV", "(<p>Billy</p><p>Bloggs</p>)"),
    "rich text entities": lambda doc, w: doc.xref_set_key(
        w[0], "RV", "(<p>Bill&#121; Bloggs</p>)"),
    "contents": lambda doc, w: doc.xref_set_key(w[0], "Contents", f"({NAME})"),
    "nested forms": _nested,
}


@pytest.mark.parametrize("where", HIDING_MORE)
def test_removed_and_checked_in_less_usual_places(tmp_path, where):
    _form(tmp_path / "in.pdf", [("A", "x"), ("Score", "85")], HIDING_MORE[where])
    clean, failures = _verify(tmp_path / "in.pdf")
    assert not clean
    assert "Form field (text): a selected item is still stored in it" in failures
    values, raw = _redact(tmp_path)
    assert values == ["85"]
    assert b"Bloggs" not in raw


@pytest.mark.parametrize("texts", [(), (NAME,)])
def test_scripts_and_actions_go_from_every_field(tmp_path, texts):
    def add(doc, w):
        script = f"<</S/JavaScript/JS(var n = 'Billy' + 'Bloggs')>>"
        doc.xref_set_key(w[0], "A", script)
        doc.xref_set_key(w[1], "AA", f"<</K {script}>>")
    _form(tmp_path / "in.pdf", [("A", "x"), ("Score", "85")], add)
    assert _verify(tmp_path / "in.pdf", ["Priya"])[1] == [
        "Form field (text): a script or action is still attached"] * 2
    values, raw = _redact(tmp_path, texts)
    assert values == ["x", "85"]
    assert b"JavaScript" not in raw


def _unreadable_font(doc, w):
    """Glyph numbers in a font that does not say which letters they are."""
    descriptor = ("<</Type/FontDescriptor/FontName/ABCDEF+Made/Flags 4/ItalicAngle 0"
                  "/Ascent 800/Descent -200/CapHeight 700/StemV 80/FontBBox[0 0 1000 1000]>>")
    font = ("<</Type/Font/Subtype/Type0/BaseFont/ABCDEF+Made/Encoding/Identity-H"
            "/DescendantFonts[<</Type/Font/Subtype/CIDFontType2/BaseFont/ABCDEF+Made"
            "/CIDSystemInfo<</Registry(Adobe)/Ordering(Identity)/Supplement 0>>"
            f"/FontDescriptor {descriptor}>>]>>")
    ap = int(doc.xref_get_key(w[0], "AP/N")[1].split()[0])
    doc.xref_set_key(ap, "Resources", f"<</Font<</F {font}>>>>")
    doc.update_stream(ap, b"BT /F 12 Tf 0 4 Td <002500260027> Tj ET")


def _unreadable_embedded_font(doc, w):
    """The same with the font inside the file, as a PDF printer leaves it."""
    page = doc[0]
    page.insert_font("F9", fontbuffer=fitz.Font("cjk").buffer)
    font = [f[0] for f in page.get_fonts() if f[4] == "F9"][0]
    doc.xref_set_key(font, "ToUnicode", "null")
    ap = int(doc.xref_get_key(w[0], "AP/N")[1].split()[0])
    doc.xref_set_key(ap, "Resources", f"<</Font<</F {font} 0 R>>>>")
    doc.update_stream(ap, b"BT /F 12 Tf 0 4 Td <002500260027> Tj ET")


@pytest.mark.parametrize("why", ["unreadable font", "unreadable embedded font", "hidden", "no view", "layer"])
def test_an_appearance_nobody_can_vouch_for_is_dropped(tmp_path, why):
    edit = {"unreadable font": _unreadable_font,
            "unreadable embedded font": _unreadable_embedded_font,
            "hidden": lambda doc, w: doc.xref_set_key(w[0], "F", "2"),
            "no view": lambda doc, w: doc.xref_set_key(w[0], "F", "36"),
            "layer": lambda doc, w: doc.xref_set_key(
                w[0], "OC", f"{doc.add_ocg('x', on=False)} 0 R")}[why]
    _form(tmp_path / "in.pdf", [("A", "plain"), ("Score", "85")], edit)
    assert _verify(tmp_path / "in.pdf")[1] == [
        "Form field (text): its stored picture cannot be checked"]
    values, raw = _redact(tmp_path)
    assert values == ["plain", "85"]           # the value itself stays
    with fitz.open(str(tmp_path / "out.pdf")) as doc:
        first, second = [w.xref for w in doc[0].widgets()]
        assert doc.xref_get_key(first, "AP")[0] == "null"
        assert doc.xref_get_key(second, "AP")[0] != "null"
        assert doc.xref_get_key(doc.pdf_catalog(), "AcroForm/NeedAppearances")[1] == "true"


def test_a_field_with_no_object_of_its_own_is_never_passed(tmp_path):
    def inline(doc, w):
        doc.xref_set_key(doc[0].xref, "Annots",
                         f"[{doc.xref_object(w[0], compressed=True)}]")
    _form(tmp_path / "in.pdf", [("A", NAME)], inline)
    assert "Form fields stored in a way that cannot be checked" in _verify(
        tmp_path / "in.pdf")[1]
    ok, msg = PDFRedactor().redact_pdf(
        tmp_path / "in.pdf", tmp_path / "out.pdf", [RedactionItem(page_num=1, text=NAME)])
    assert not ok and "cannot be checked" in msg


def test_the_redacted_form_keeps_its_look(tmp_path):
    """Tick boxes, lists and buttons with nothing in them are left as drawn."""
    doc = fitz.open()
    page = doc.new_page()
    for i, (kind, value) in enumerate([
            (fitz.PDF_WIDGET_TYPE_CHECKBOX, True), (fitz.PDF_WIDGET_TYPE_COMBOBOX, "Red"),
            (fitz.PDF_WIDGET_TYPE_LISTBOX, "Blue"), (fitz.PDF_WIDGET_TYPE_TEXT, "caf\u00e9 \u2019")]):
        w = fitz.Widget()
        w.field_name, w.field_type, w.field_value = f"f{i}", kind, value
        w.choice_values = ["Red", "Blue"] if value in ("Red", "Blue") else None
        w.rect = fitz.Rect(72, 100 + 40 * i, 200, 125 + 40 * i)
        page.add_widget(w)
    before = page.get_pixmap().samples
    doc.save(str(tmp_path / "in.pdf"))
    doc.close()
    _redact(tmp_path)
    with fitz.open(str(tmp_path / "out.pdf")) as doc:
        assert doc[0].get_pixmap().samples == before


class TestAFullNameWrittenInAnotherOrder:
    """Only the full name is selected; the field has it surname first."""

    FULL = "Zachary Quillfeather"

    @pytest.mark.parametrize("value", [
        "Quillfeather, Zachary",
        "QUILLFEATHER,ZACHARY",
        "Quillfeather/zachary",
        "Quillfeather\nZachary James",
        "Zachary James Quillfeather",
        "Mother of Quillfeather; first name Zachary",
        "Quillfeather's, Zachary",
    ])
    def test_the_field_goes(self, tmp_path, value):
        _form(tmp_path / "in.pdf", [("A", "x"), ("Score", "85")],
              lambda doc, w: doc.xref_set_key(w[0], "V", fitz.get_pdf_str(value)))
        # The check objects to what the removal takes, so neither can drift.
        assert not _verify(tmp_path / "in.pdf", [self.FULL])[0]
        values, raw = _redact(tmp_path, [self.FULL])
        assert values == ["85"]
        assert b"quillfeather" not in raw.lower()

    @pytest.mark.parametrize("value", [
        "Zachary", "Quillfeather, Mary", "Zacharys Quillfeather", "Quillfeathers, Zachary"])
    def test_one_of_the_words_alone_is_left(self, tmp_path, value):
        _form(tmp_path / "in.pdf", [("A", value)])
        assert _redact(tmp_path, [self.FULL])[0] == [value]

    def test_the_words_must_share_a_field(self, tmp_path):
        _form(tmp_path / "in.pdf", [("First", "Zachary"), ("Last", "Quillfeather")])
        assert _redact(tmp_path, [self.FULL])[0] == ["Zachary", "Quillfeather"]

    @pytest.mark.parametrize("selected, value", [
        ("Zachary James Quillfeather", "Quillfeather, Zachary James"),
        ("Zachary James Quillfeather", "Quillfeather, James Zachary"),
        ("Pat O'Brien", "O\u2019Brien, Pat"),
        ("Mei Li", "LI, Mei"),
        ("Zo\u00eb Smith-Jones", "Smith-Jones, Zoe\u0308"),
        ("J. Quillfeather", "Quillfeather, J."),
    ])
    def test_other_shapes_of_name(self, tmp_path, selected, value):
        _form(tmp_path / "in.pdf", [("A", "x")],
              lambda doc, w: doc.xref_set_key(w[0], "V", fitz.get_pdf_str(value)))
        assert _redact(tmp_path, [selected])[0] == []

    def test_a_word_given_twice_must_be_there_twice(self, tmp_path):
        _form(tmp_path / "in.pdf", [("A", "Mohamed, Mohamed Ali"), ("B", "Mohamed Ali")])
        assert _redact(tmp_path, ["Mohamed Ali Mohamed"])[0] == ["Mohamed Ali"]

    def test_a_five_word_name(self, tmp_path):
        full = "Maria Elena de Santos Quillfeather"
        _form(tmp_path / "in.pdf", [("A", "de Santos Quillfeather, Maria Elena"),
                                    ("B", "Santos Quillfeather, Maria Elena")])
        assert _redact(tmp_path, [full])[0] == ["Santos Quillfeather, Maria Elena"]

    def test_a_very_long_answer_with_the_words_far_apart(self, tmp_path):
        words = [f"word{i}" for i in range(5000)]
        with_both = " ".join(["Quillfeather", *words, "Zachary"])
        with_one = " ".join(["Quillfeather", *words])
        _form(tmp_path / "in.pdf", [("A", with_both), ("B", with_one)])
        assert _redact(tmp_path, [self.FULL])[0] == [with_one]

    @pytest.mark.parametrize("key", ["T", "TU", "TM"])
    def test_a_field_name_or_tooltip(self, tmp_path, key):
        _form(tmp_path / "in.pdf", [("A", "85")],
              lambda doc, w: doc.xref_set_key(w[0], key, "(Quillfeather, Zachary)"))
        assert not _verify(tmp_path / "in.pdf", [self.FULL])[0]
        values, raw = _redact(tmp_path, [self.FULL])
        assert values == ["85"] and b"Quillfeather" not in raw

    def test_what_the_box_draws(self, tmp_path):
        """The value is harmless and the stored picture is not."""
        def edit(doc, w):
            ap = int(doc.xref_get_key(w[0], "AP/N")[1].split()[0])
            doc.update_stream(ap, doc.xref_stream(ap).replace(b"HOLD", b"Quillfeather, Zachary"))
            doc.xref_set_key(w[0], "V", "(85)")
        _form(tmp_path / "in.pdf", [("A", "HOLD"), ("B", "ok")], edit)
        with fitz.open(str(tmp_path / "in.pdf")) as doc:
            field = next(f for f in form_fields.read_form(doc).values() if "85" in f.values)
            assert any("Quillfeather, Zachary" in v for v in field.values)
        assert not _verify(tmp_path / "in.pdf", [self.FULL])[0]
        assert _redact(tmp_path, [self.FULL])[0] == ["ok"]

    def test_words_are_not_joined_across_a_value_and_a_label(self, tmp_path):
        _form(tmp_path / "in.pdf", [("Zachary", "Quillfeather")])
        assert _redact(tmp_path, [self.FULL])[0] == ["Quillfeather"]

    @pytest.mark.parametrize("selected, value", [
        ("Smith-Jones", "Jones, Smith"), ("12/03/2015", "03/12/2015")])
    def test_one_word_is_not_taken_apart(self, tmp_path, selected, value):
        _form(tmp_path / "in.pdf", [("A", value)])
        assert _redact(tmp_path, [selected])[0] == [value]

    def test_page_text_is_not_judged_this_way(self, tmp_path):
        """The rule is for form fields: on the page it would fail good files."""
        _form(tmp_path / "in.pdf", [("A", "x")],
              lambda doc, w: doc[0].insert_text((72, 400), "Quillfeather, Zachary"))
        assert _redact(tmp_path, [self.FULL])[0] == ["x"]
