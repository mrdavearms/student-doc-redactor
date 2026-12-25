"""
Reads and clears the text a PDF form field keeps outside the page content.

A field's value is not on the page: it sits in the field's own object, or in a
parent field the visible box inherits from, and again in the box's drawn
appearance. The redactor (deciding what to delete) and the residue verifier
(deciding what is left) both read it through field_strings(), so the verifier
can never see a string the redactor did not.

An object that cannot be read raises. Both callers treat that as a failure.
"""

import re
from typing import Iterator, List, Set, Tuple

import fitz

# What the user typed, chose, or could choose, and what the box shows.
_VALUE_KEYS = ("V", "DV", "RV", "Opt", "AS", "MK/CA", "MK/RC", "MK/AC")
_CLEARABLE = ("V", "DV", "RV", "Opt", "AS", "MK", "AP")
# The field's names: its own, its tooltip and its export name.
_LABEL_KEYS = ("T", "TU", "TM")

_REF = re.compile(r"(\d+) \d+ R")
# A string in PDF syntax: (literal, brackets balanced one level) or <hex>.
_STRING = rb"\((?:\\.|[^()\\]|\((?:\\.|[^()\\])*\))*\)|(?<!<)<[0-9A-Fa-f\s]+>(?!>)"
_STRING_RE = re.compile(_STRING, re.DOTALL)
# What draws text in an appearance: [strings and kerning] TJ, or a string.
_SHOWN_RE = re.compile(
    rb"\[((?:" + _STRING + rb"|[^\]()<>])*)\]\s*TJ|(" + _STRING + rb")", re.DOTALL)
_TJ_PART_RE = re.compile(rb"(" + _STRING + rb")|([+-]?[\d.]+)", re.DOTALL)
_ESCAPE_RE = re.compile(rb"\\([0-7]{1,3}|\r\n|.)", re.DOTALL)
_ESCAPES = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f",
            b"\n": b"", b"\r": b"", b"\r\n": b""}


def _string_bytes(token: bytes) -> bytes:
    if token.startswith(b"<"):
        digits = re.sub(rb"\s", b"", token[1:-1])
        return bytes.fromhex((digits + b"0" * (len(digits) % 2)).decode())

    def unescape(m):
        e = m.group(1)
        return bytes([int(e, 8) & 255]) if e[:1].isdigit() and e[0] < 56 else _ESCAPES.get(e, e)
    return _ESCAPE_RE.sub(unescape, token[1:-1])


def _decode(data: bytes) -> str:
    """A text string's characters. Quotes differ between PDF's own encoding
    (0x8F, 0x90) and Windows' (0x91, 0x92), which appearances use."""
    if data.startswith((b"\xfe\xff", b"\xff\xfe")):
        return data.decode("utf-16", "replace")
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", "replace")
    return data.decode("latin-1").translate(
        {0x8f: "\u2018", 0x90: "\u2019", 0x91: "\u2018", 0x92: "\u2019"})


def _name(value: str) -> str:
    """/Zachary#20Q → Zachary Q"""
    raw = re.sub(rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m.group(1), 16)]),
                 value.lstrip("/").encode("utf-8"))
    return raw.decode("utf-8", "replace")


def _strings(doc: fitz.Document, kind: str, value: str, depth: int = 0) -> List[str]:
    """Every string in an object, following references."""
    if kind == "null" or depth > 5:
        return []
    if kind == "string":
        return [value]
    if kind == "name":
        return [_name(value)]
    if kind == "xref":
        xref = int(value.split()[0])
        if doc.xref_is_stream(xref):
            # Long and rich-text values; the markup is not part of the text.
            return [re.sub(r"<[^>]*>", "", _decode(doc.xref_stream(xref)))]
        return _strings(doc, "object", doc.xref_object(xref, compressed=True), depth + 1)
    found = [_decode(_string_bytes(t)) for t in _STRING_RE.findall(value.encode("utf-8"))]
    for ref in _REF.findall(_STRING_RE.sub(b"", value.encode("utf-8")).decode("utf-8")):
        found += _strings(doc, "xref", ref, depth + 1)
    return found


def _drawn_text(stream: bytes) -> str:
    """The text an appearance stream draws, one line per drawing instruction."""
    lines = []
    for array, single in _SHOWN_RE.findall(stream):
        if single:
            lines.append(_decode(_string_bytes(single)))
            continue
        text = ""
        for string, kerning in _TJ_PART_RE.findall(array):
            if string:
                text += _decode(_string_bytes(string))
            elif float(kerning) < -200:   # a gap wide enough to be a space
                text += " "
        lines.append(text)
    return "\n".join(lines)


def _appearance_strings(doc: fitz.Document, xref: int) -> List[str]:
    found = []
    for state in ("N", "D", "R"):
        kind, value = doc.xref_get_key(xref, f"AP/{state}")
        if kind == "xref" and not doc.xref_is_stream(int(value.split()[0])):
            kind, value = "dict", doc.xref_object(int(value.split()[0]), compressed=True)
        if kind == "dict":
            # One appearance per state, the state's name being the answer.
            found += [_name(n) for n in re.findall(r"/([^\s/<>\[\]()]+)", value)]
        if kind in ("dict", "xref"):
            for ref in _REF.findall(value):
                if doc.xref_is_stream(int(ref)):
                    found.append(_drawn_text(doc.xref_stream(int(ref))))
    return found


def value_strings(doc: fitz.Document, xref: int) -> List[str]:
    """The text one field object holds as its value, choices or appearance."""
    found = []
    for key in _VALUE_KEYS:
        found += _strings(doc, *doc.xref_get_key(xref, key))
    return found + _appearance_strings(doc, xref)


def label_strings(doc: fitz.Document, xref: int) -> List[str]:
    """The field's name, tooltip and export name."""
    found = []
    for key in _LABEL_KEYS:
        found += _strings(doc, *doc.xref_get_key(xref, key))
    return found


def parents(doc: fitz.Document, xref: int) -> Iterator[int]:
    """The fields this one inherits from, nearest first."""
    seen = {xref}
    while True:
        kind, ref = doc.xref_get_key(xref, "Parent")
        if kind != "xref":
            return
        xref = int(ref.split()[0])
        if xref in seen:
            return
        seen.add(xref)
        yield xref


def field_kind(doc: fitz.Document, xref: int) -> str:
    """The kind of field in plain words, for messages. Never its name."""
    for owner in (xref, *parents(doc, xref)):
        kind, value = doc.xref_get_key(owner, "FT")
        if kind == "name":
            return {"/Tx": "text", "/Btn": "button", "/Ch": "choice",
                    "/Sig": "signature"}.get(value, "unknown")
    return "unknown"


def all_field_xrefs(doc: fitz.Document) -> List[int]:
    """Every field and form box in the file, on a page or not."""
    found: Set[int] = set()
    for xref in range(1, doc.xref_length()):
        if (doc.xref_get_key(xref, "Subtype")[1] == "/Widget"
                or doc.xref_get_key(xref, "FT")[0] == "name"):
            found.add(xref)
            found.update(parents(doc, xref))
    # A field with neither key can still be listed by the form itself.
    todo = _refs(doc, doc.pdf_catalog(), "AcroForm/Fields") + [
        kid for xref in found for kid in _refs(doc, xref, "Kids")]
    seen: Set[int] = set()
    while todo:
        xref = todo.pop()
        if xref not in seen:
            seen.add(xref)
            todo += _refs(doc, xref, "Kids")
    return sorted(found | seen)


def _refs(doc: fitz.Document, xref: int, key: str) -> List[int]:
    """The objects an array lists, whether it is stored inline or not."""
    kind, value = doc.xref_get_key(xref, key)
    if kind == "xref":
        value = doc.xref_object(int(value.split()[0]), compressed=True)
    elif kind != "array":
        return []
    return [int(r) for r in _REF.findall(value)]


def clear_values(doc: fitz.Document, xref: int) -> None:
    for key in _CLEARABLE:
        if doc.xref_get_key(xref, key)[0] != "null":
            doc.xref_set_key(xref, key, "null")


def clear_labels(doc: fitz.Document, xref: int) -> None:
    """A neutral name, because a field without one is not a field. One made-up
    word, so it cannot itself be a selected name (Field is a surname)."""
    if doc.xref_get_key(xref, "T")[0] != "null":
        doc.xref_set_key(xref, "T", f"(x{xref})")
    for key in ("TU", "TM"):
        if doc.xref_get_key(xref, key)[0] != "null":
            doc.xref_set_key(xref, key, "null")


def _xfa(doc: fitz.Document) -> Tuple[int, str]:
    """Where the form's /XFA entry would be: (object, key)."""
    catalog = doc.pdf_catalog()
    kind, value = doc.xref_get_key(catalog, "AcroForm")
    if kind == "xref":
        return int(value.split()[0]), "XFA"
    return catalog, "AcroForm/XFA"


def has_xfa(doc: fitz.Document) -> bool:
    """/XFA is a second copy of the whole form, answers included, as XML."""
    return doc.xref_get_key(*_xfa(doc))[0] != "null"


def strip_xfa(doc: fitz.Document) -> None:
    if has_xfa(doc):
        doc.xref_set_key(*_xfa(doc), "null")
