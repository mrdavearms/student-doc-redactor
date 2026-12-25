"""
Reads and clears the text a PDF form field keeps outside the page content.

A field's value is not on the page: it sits in the field's own object, or in a
parent field the visible box inherits from, and again in the box's drawn
appearance. The redactor (deciding what to remove) and the residue verifier
(deciding what is left) both work from read_form(), so the verifier can never
object to something the redactor was not shown.

What cannot be read is never passed: an appearance in unknown characters is
marked `drop_appearance`, a layout this module cannot follow is reported by
has_inline_fields(), and an object that cannot be read at all raises.
"""

import html
import re
import unicodedata
from dataclasses import dataclass
from itertools import combinations, permutations
from math import perm
from typing import Dict, Iterator, List, Set, Tuple

import fitz

# What the user typed, chose, or could choose, and what the box shows.
_VALUE_KEYS = ("V", "DV", "RV", "Opt", "AS", "Contents", "MK/CA", "MK/RC", "MK/AC")
_CLEARABLE = ("V", "DV", "RV", "Opt", "AS", "Contents", "MK", "AP")
# The field's names: its own, its tooltip and its export name.
_LABEL_KEYS = ("T", "TU", "TM")
# Scripts and other actions. They can hold any value and a copy needs none.
_ACTION_KEYS = ("A", "AA")

# /F bits: invisible, hidden, not shown on screen.
_NOT_SHOWN = 1 | 2 | 32

# A word of an answer: letters and digits, apostrophes inside it included.
_WORD_RE = re.compile(r"[^\W_]+(?:['\u2018\u2019\u02bc][^\W_]+)*")
_POSSESSIVE_RE = re.compile(r"(?<=.)['\u2018\u2019\u02bc]s$", re.IGNORECASE)
# How many words of a selected item may be found out of order, and how many
# orders of an answer's words to write out before trying only nearby ones.
_REORDERED_WORDS = (2, 3, 4)
_MOST_ORDERS = 3000

_REF = re.compile(r"(\d+) \d+ R")
# A string in PDF syntax: (literal, brackets balanced one level) or <hex>.
_STRING = rb"\((?:\\.|[^()\\]|\((?:\\.|[^()\\])*\))*\)|(?<!<)<[0-9A-Fa-f\s]+>(?!>)"
_STRING_RE = re.compile(_STRING, re.DOTALL)
# What draws text in an appearance: [strings and kerning] TJ, or a string.
_SHOWN_RE = re.compile(
    rb"\[((?:" + _STRING + rb"|[^\]()<>])*)\]\s*TJ|(" + _STRING + rb")", re.DOTALL)
_TJ_PART_RE = re.compile(rb"(" + _STRING + rb")|([+-]?(?:\d+\.?\d*|\.\d+))", re.DOTALL)
_ESCAPE_RE = re.compile(rb"\\([0-7]{1,3}|\r\n|.)", re.DOTALL)
_ESCAPES = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f",
            b"\n": b"", b"\r": b"", b"\r\n": b""}

# PDFDocEncoding where it differs from Latin-1 (PDF 32000-1, annex D.3).
_PDFDOC = {
    **dict(zip(range(0x18, 0x20), "\u02d8\u02c7\u02c6\u02d9\u02dd\u02db\u02da\u02dc")),
    **dict(zip(range(0x80, 0x9f), (
        "\u2022\u2020\u2021\u2026\u2014\u2013\u0192\u2044\u2039\u203a\u2212\u2030"
        "\u201e\u201c\u201d\u2018\u2019\u201a\u2122\ufb01\ufb02\u0141\u0152\u0160"
        "\u0178\u017d\u0131\u0142\u0153\u0161\u017e"))),
    0xa0: "\u20ac",
}
_PDFDOC_BYTES = {ord(char): byte for byte, char in _PDFDOC.items()}


def _string_bytes(token: bytes) -> bytes:
    if token.startswith(b"<"):
        digits = re.sub(rb"\s", b"", token[1:-1])
        return bytes.fromhex((digits + b"0" * (len(digits) % 2)).decode())

    def unescape(m):
        e = m.group(1)
        return bytes([int(e, 8) & 255]) if e[:1] in b"01234567" else _ESCAPES.get(e, e)
    return _ESCAPE_RE.sub(unescape, token[1:-1])


def _windows(data: bytes) -> str:
    """Windows-1252; its five unused bytes stay as they are."""
    return "".join(bytes([b]).decode("cp1252", "ignore") or chr(b) for b in data)


def _decodings(data: bytes) -> List[str]:
    """
    Every reading of a string's bytes. A marked string has one. An unmarked one
    is PDFDocEncoding by the standard, but appearances use Windows-1252 and
    some programs write values in it too, and the two disagree on quotes.
    """
    if data.startswith((b"\xfe\xff", b"\xff\xfe")):
        # An escape pair marks a change of language, not text.
        return [re.sub("\x1b[^\x1b]*\x1b", "", data.decode("utf-16", "replace"))]
    if data.startswith(b"\xef\xbb\xbf"):
        return [data[3:].decode("utf-8", "replace")]
    return list(dict.fromkeys(
        [data.decode("latin-1").translate(_PDFDOC), _windows(data)]))


def _other_reading(text: str) -> List[str]:
    """`text`, which MuPDF read as PDFDocEncoding, and as Windows-1252."""
    try:
        data = text.translate(_PDFDOC_BYTES).encode("latin-1")
    except UnicodeEncodeError:
        return [text]   # it was marked Unicode
    return list(dict.fromkeys([text, _windows(data)]))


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
        return _other_reading(value)
    if kind == "name":
        return [_name(value)]
    if kind == "xref":
        xref = int(value.split()[0])
        if doc.xref_is_stream(xref):
            return _decodings(doc.xref_stream(xref))
        return _strings(doc, "object", doc.xref_object(xref, compressed=True), depth + 1)
    raw = value.encode("utf-8")
    found = [text for token in _STRING_RE.findall(raw)
             for text in _decodings(_string_bytes(token))]
    rest = _STRING_RE.sub(b"", raw).decode("utf-8")
    if kind == "object" and rest.startswith("/"):
        found.append(_name(rest))
    for ref in _REF.findall(rest):
        found += _strings(doc, "xref", ref, depth + 1)
    return found


def _without_markup(text: str) -> List[str]:
    """Rich text is XML: a name can be split by tags or spelt in entities."""
    bare = [text, re.sub(r"<[^>]*>", "", text), re.sub(r"<[^>]*>", " ", text)]
    return list(dict.fromkeys(bare + [html.unescape(t) for t in bare]))


def _drawn_strings(stream: bytes) -> List[str]:
    """What the instructions of an appearance draw, byte for byte: one text per
    decoding, one line per instruction."""
    readings = []
    for pick in (0, -1):   # PDFDocEncoding, Windows-1252
        lines = []
        for array, single in _SHOWN_RE.findall(stream):
            if single:
                lines.append(_decodings(_string_bytes(single))[pick])
                continue
            text = ""
            for string, kerning in _TJ_PART_RE.findall(array):
                if string:
                    text += _decodings(_string_bytes(string))[pick]
                elif float(kerning) < -200:   # a gap wide enough to be a space
                    text += " "
            lines.append(text)
        readings.append("\n".join(lines))
    return list(dict.fromkeys(readings))


def _in_other_orders(texts: List[str]) -> List[str]:
    """
    The words of each answer again, in every order, so that a selected
    "Zachary Quillfeather" is found in "Quillfeather, Zachary". Whole words and
    one answer at a time.

    The redactor and the verifier both look for a selected item in the strings
    read_form() gives them, so adding the orders here reaches both alike. In an
    answer with too many words for that, only words near each other are tried.
    """
    found, done = [], set()
    for text in texts:
        text = unicodedata.normalize("NFKC", text)
        plain = [_POSSESSIVE_RE.sub("", w) for w in _WORD_RE.findall(text)]
        # As typed, for a selected item with a full stop in it ("J. Smith").
        typed = re.split(r"[\s,;_]+", text.strip())
        for words in (plain, typed):
            key = tuple(w.casefold() for w in words)
            if len(words) < 2 or key in done:
                continue
            done.add(key)
            distinct = list(dict(zip(key, words)).values())
            orders = []
            for size in _REORDERED_WORDS:
                if perm(len(distinct), size) <= _MOST_ORDERS:
                    orders += permutations(distinct, size)
                    continue
                for i in range(len(words)):
                    # Each group once: those that include its first word.
                    orders += (o for others in combinations(words[i + 1:i + 5], size - 1)
                               for o in permutations((words[i], *others)))
            found.append("\n".join(" ".join(o) for o in orders))
    return found


def _form_streams(doc: fitz.Document, xref: int, seen: Set[int]
                  ) -> Iterator[Tuple[int, bytes]]:
    """(xref, instructions) of an appearance and of every form it draws."""
    if xref in seen or not doc.xref_is_stream(xref):
        return
    seen.add(xref)
    if doc.xref_get_key(xref, "Subtype")[1] == "/Image":
        return
    yield xref, doc.xref_stream(xref)
    kind, value = doc.xref_get_key(xref, "Resources/XObject")
    if kind == "xref":
        value = doc.xref_object(int(value.split()[0]), compressed=True)
    for ref in _REF.findall(value):
        yield from _form_streams(doc, int(ref), seen)


def _page_text(doc: fitz.Document, appearance: int, fonts: str) -> str:
    """
    The appearance's text as MuPDF reads it, through its fonts and any forms
    inside it. Shown on a scratch page, so a hidden box is read as well.
    """
    page = doc.new_page()
    content = doc.get_new_xref()
    doc.update_object(content, "<<>>")
    doc.update_stream(content, b"/X Do", new=True)
    doc.xref_set_key(page.xref, "Resources", f"<</XObject<</X {appearance} 0 R>>{fonts}>>")
    doc.xref_set_key(page.xref, "Contents", f"{content} 0 R")
    # flags=0: keep text outside the page, and mark a character the font does
    # not identify (U+FFFD) instead of passing its glyph number off as one.
    return page.get_text(flags=0)


def _uses_nameless_font(doc: fitz.Document, xref: int, stream: bytes) -> bool:
    """
    Whether these instructions draw text in a font that numbers its shapes and
    does not say which letters they are. MuPDF marks those characters unknown
    when the font is embedded, but swaps in another font's when it is not.
    """
    for font in re.findall(rb"/([^\s/<>\[\]()]+)\s+[+-]?[\d.]+\s+Tf", stream):
        name = font.decode("latin-1")
        for owner, key in ((xref, f"Resources/Font/{name}"),
                           (doc.pdf_catalog(), f"AcroForm/DR/Font/{name}")):
            if doc.xref_get_key(owner, key)[0] == "null":
                continue
            if (doc.xref_get_key(owner, f"{key}/Subtype")[1] == "/Type0"
                    and doc.xref_get_key(owner, f"{key}/ToUnicode")[0] == "null"
                    and doc.xref_get_key(owner, f"{key}/Encoding")[1].startswith("/Identity")):
                return True
            break
    return False


def _is_unreadable(text: str, drawn: List[str]) -> bool:
    if any(c == "\ufffd" or "\ue000" <= c <= "\uf8ff" for c in text):
        return True
    return not text.strip() and any(d.strip() for d in drawn)


def _read_appearance(doc: fitz.Document, xref: int, fonts: str) -> Tuple[List[str], bool]:
    """(texts, whether any of it could not be read)"""
    found, unreadable = [], False
    for state in ("N", "D", "R"):
        kind, value = doc.xref_get_key(xref, f"AP/{state}")
        if kind == "xref" and not doc.xref_is_stream(int(value.split()[0])):
            kind, value = "dict", doc.xref_object(int(value.split()[0]), compressed=True)
        if kind == "dict":
            # One appearance per state, the state's name being the answer.
            found += [_name(n) for n in re.findall(r"/([^\s/<>\[\]()]+)", value)]
        if kind not in ("dict", "xref"):
            continue
        for ref in map(int, _REF.findall(value)):
            if not doc.xref_is_stream(ref):
                continue
            drawn = []
            for form, stream in _form_streams(doc, ref, set()):
                drawn += _drawn_strings(stream)
                unreadable = unreadable or _uses_nameless_font(doc, form, stream)
            try:
                text = _page_text(doc, ref, fonts)
            except Exception:
                text, unreadable = "", True
            unreadable = unreadable or _is_unreadable(text, drawn)
            found += [text, *drawn]
    return found, unreadable


@dataclass
class Field:
    """One field or form box. `values` and `labels` hold every reading of
    every string, so any of them may be a wrong reading. `values` also has each
    answer's words in other orders (_in_other_orders)."""
    kind: str                # in plain words, for messages
    values: List[str]        # value, default, choices, caption, appearance
    labels: List[str]        # name, tooltip, export name
    parents: List[int]       # the fields it inherits from, nearest first
    drop_appearance: bool    # it has one that is unreadable or never shown
    has_action: bool


def read_form(doc: fitz.Document) -> Dict[int, Field]:
    """
    Every field and form box in the file, by xref, on a page or not.

    Adds scratch pages to `doc`, so give it a handle opened for this and never
    save it. The xrefs are the same as in any other handle on the file.
    """
    # An appearance may use the form's own fonts without listing them.
    kind, value = doc.xref_get_key(doc.pdf_catalog(), "AcroForm/DR/Font")
    fonts = f"/Font {value}" if kind in ("dict", "xref") else ""
    on_a_page = {a[0] for page in doc for a in page.annot_xrefs()}

    form = {}
    for xref in _field_xrefs(doc):
        values = []
        for key in _VALUE_KEYS:
            texts = _strings(doc, *doc.xref_get_key(xref, key))
            if key == "RV":
                texts = [t for text in texts for t in _without_markup(text)]
            values += texts
        labels = [t for key in _LABEL_KEYS
                  for t in _strings(doc, *doc.xref_get_key(xref, key))]
        drawn, unreadable = _read_appearance(doc, xref, fonts)
        form[xref] = Field(
            kind=_kind(doc, xref),
            values=values + drawn + _in_other_orders(values + drawn),
            labels=labels,
            parents=list(_parents(doc, xref)),
            drop_appearance=doc.xref_get_key(xref, "AP")[0] != "null" and (
                unreadable or xref not in on_a_page or _is_hidden(doc, xref)),
            has_action=any(doc.xref_get_key(xref, k)[0] != "null" for k in _ACTION_KEYS),
        )
    return form


def _is_hidden(doc: fitz.Document, xref: int) -> bool:
    """A box the page render may not show: flagged so, on a layer, or no size."""
    kind, flags = doc.xref_get_key(xref, "F")
    if kind == "int" and int(flags) & _NOT_SHOWN:
        return True
    if doc.xref_get_key(xref, "OC")[0] != "null":
        return True
    corners = [float(n) for n in re.findall(
        r"[+-]?(?:\d+\.?\d*|\.\d+)", doc.xref_get_key(xref, "Rect")[1])]
    return len(corners) == 4 and (
        corners[0] == corners[2] or corners[1] == corners[3])


def _parents(doc: fitz.Document, xref: int) -> Iterator[int]:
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


def _kind(doc: fitz.Document, xref: int) -> str:
    for owner in (xref, *_parents(doc, xref)):
        kind, value = doc.xref_get_key(owner, "FT")
        if kind == "name":
            return {"/Tx": "text", "/Btn": "button", "/Ch": "choice",
                    "/Sig": "signature"}.get(value, "unknown")
    return "unknown"


def _field_xrefs(doc: fitz.Document) -> List[int]:
    found: Set[int] = set()
    for xref in range(1, doc.xref_length()):
        if (doc.xref_get_key(xref, "Subtype")[1] == "/Widget"
                or doc.xref_get_key(xref, "FT")[0] == "name"):
            found.add(xref)
            found.update(_parents(doc, xref))
    # A field with neither key can still be listed by the form itself.
    todo = [int(r) for r in _REF.findall(_array(doc, doc.pdf_catalog(), "AcroForm/Fields"))]
    todo += found
    seen: Set[int] = set()
    while todo:
        xref = todo.pop()
        if xref not in seen:
            seen.add(xref)
            todo += [int(r) for r in _REF.findall(_array(doc, xref, "Kids"))]
    return sorted(seen)


def _array(doc: fitz.Document, xref: int, key: str) -> str:
    """An array's text without its strings, stored inline or not."""
    kind, value = doc.xref_get_key(xref, key)
    if kind == "xref":
        value = doc.xref_object(int(value.split()[0]), compressed=True)
    elif kind != "array":
        return ""
    return _STRING_RE.sub(b"", value.encode("utf-8")).decode("utf-8")


def has_inline_fields(doc: fitz.Document) -> bool:
    """Fields written inside another object have no xref, so read_form cannot
    see them. Allowed by the standard, but no known program does it."""
    if any(re.search(r"/Subtype\s*/Widget\b", _array(doc, page.xref, "Annots"))
           for page in doc):
        return True
    return "<<" in _array(doc, doc.pdf_catalog(), "AcroForm/Fields") or any(
        "<<" in _array(doc, xref, "Kids") for xref in _field_xrefs(doc))


def _clear(doc: fitz.Document, xref: int, keys) -> None:
    for key in keys:
        if doc.xref_get_key(xref, key)[0] != "null":
            doc.xref_set_key(xref, key, "null")


def clear_values(doc: fitz.Document, xref: int) -> None:
    _clear(doc, xref, _CLEARABLE)


def clear_labels(doc: fitz.Document, xref: int) -> None:
    """A neutral name, because a field without one is not a field. One made-up
    word, so it cannot itself be a selected name (Field is a surname)."""
    if doc.xref_get_key(xref, "T")[0] != "null":
        doc.xref_set_key(xref, "T", f"(x{xref})")
    _clear(doc, xref, ("TU", "TM"))


def clear_actions(doc: fitz.Document, xref: int) -> None:
    _clear(doc, xref, _ACTION_KEYS)


def clear_appearance(doc: fitz.Document, xref: int) -> None:
    """PDF readers draw the box again from its value, which has been checked."""
    _clear(doc, xref, ("AP",))
    owner, prefix = _acroform(doc)
    if doc.xref_get_key(owner, prefix + "Fields")[0] != "null":
        doc.xref_set_key(owner, prefix + "NeedAppearances", "true")


def _acroform(doc: fitz.Document) -> Tuple[int, str]:
    """Where the form's own entries are: (object, key prefix)."""
    catalog = doc.pdf_catalog()
    kind, value = doc.xref_get_key(catalog, "AcroForm")
    if kind == "xref":
        return int(value.split()[0]), ""
    return catalog, "AcroForm/"


def has_xfa(doc: fitz.Document) -> bool:
    """/XFA is a second copy of the whole form, answers included, as XML."""
    owner, prefix = _acroform(doc)
    return doc.xref_get_key(owner, prefix + "XFA")[0] != "null"


def strip_xfa(doc: fitz.Document) -> None:
    owner, prefix = _acroform(doc)
    _clear(doc, owner, (prefix + "XFA",))
