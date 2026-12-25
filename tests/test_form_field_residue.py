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
