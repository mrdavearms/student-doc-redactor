"""Speed and sameness check of the engine on SYNTHETIC documents.

Builds a fixed set of made-up documents in a temporary folder, runs each one
through the service layer (extraction, detection, redaction, the three
verifiers, de-identification) and reports two things:

  - the best wall time of N runs, per stage and per document;
  - fingerprints (SHA-256) of everything the engine decided or wrote.

A change made for speed must leave every fingerprint as it was:

    venv/bin/python3.13 scripts/bench.py --json before.json
    ... change the engine ...
    venv/bin/python3.13 scripts/bench.py --json after.json --compare before.json

Fingerprints are comparable only on one machine with one set of library
versions: another MuPDF, Tesseract or font draws and reads differently.

Never point it at real documents. It takes no input path for that reason.

Exit: 0 finished (and equal to --compare), 1 a fingerprint differs or is not
the same in every run, 2 could not run.
"""
import argparse
import hashlib
import io
import json
import os
import random
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
for folder in (REPO, REPO / "tests", REPO / "src" / "core", REPO / "scripts"):
    sys.path.insert(0, str(folder))

import fitz  # noqa: E402
import pytesseract  # noqa: E402
from PIL import Image  # noqa: E402

from security_fixtures import text_png  # noqa: E402
from verify_e2e import EMAIL, PARENT, PHONE, STUDENT  # noqa: E402
from src.services.deidentification_service import (  # noqa: E402
    DeidentificationService, DeidentifyRequest)
from src.services.detection_service import DetectionService  # noqa: E402
from src.services.redaction_service import (  # noqa: E402
    RedactionRequest, RedactionService)

STAGES = ["extract", "detect", "redact", "verify text", "verify ocr",
          "verify residue", "de-identify"]
RENDER_DPI = 100   # of the redacted output, for its fingerprint

WORDS = ("reading writing number class teacher report progress support weekly "
         "assessment skills confident practice group lesson young grace term "
         "listening spelling answers questions improved steady careful often "
         "school morning task finished strategies fluency comprehension").split()


# ── The documents ─────────────────────────────────────────────────────────

def _page_lines(number: int) -> list:
    rng = random.Random(number)
    first = STUDENT.split()[0]
    lines = [f"Page {number} of the support report", "",
             f"Student: {STUDENT}", f"Parent/Guardian: {PARENT}"]
    if number % 3 == 1:
        lines += [f"Phone: {PHONE}", f"Email: {EMAIL}"]
    lines.append("")
    for i in range(34):
        line = " ".join(rng.choice(WORDS) for _ in range(9)).capitalize() + "."
        if i % 9 == 4:
            line = f"{first} worked with Ms Young on {rng.choice(WORDS)} tasks this week."
        lines.append(line)
    return lines


def _write_page(page, number: int, lines=None) -> None:
    for i, line in enumerate(lines or _page_lines(number)):
        page.insert_text((60, 60 + 17 * i), line, fontsize=11)


def _scan_image(number: int, dpi: int, turn: int = 0) -> bytes:
    """A photocopier's picture of a page: grey, with fixed speckle, as JPEG."""
    with fitz.open() as doc:
        page = doc.new_page()
        _write_page(page, number)
        pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY)
        img = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    rng = random.Random(1000 + number)
    for _ in range(4000):
        img.putpixel((rng.randrange(img.width), rng.randrange(img.height)), 150)
    if turn:
        img = img.rotate(turn, expand=True)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return buf.getvalue()


def _scan(path: Path, pages: int, dpi: int, turn: int = 0) -> None:
    with fitz.open() as doc:
        for n in range(1, pages + 1):
            size = (842, 595) if turn in (90, 270) else (595, 842)
            page = doc.new_page(width=size[0], height=size[1])
            page.insert_image(page.rect, stream=_scan_image(n, dpi, turn),
                              keep_proportion=False)
            page.set_rotation(turn)
        doc.save(str(path))


def _text_report(path: Path) -> None:
    with fitz.open() as doc:
        for n in range(1, 11):
            _write_page(doc.new_page(), n)
        doc.save(str(path))


def _mixed(path: Path) -> None:
    """Text pages with pasted screenshots, one scanned page, one shared logo."""
    with fitz.open() as doc:
        logo = 0
        for n in range(1, 7):
            page = doc.new_page()
            if n == 4:
                page.insert_image(page.rect, stream=_scan_image(n, 200))
                continue
            _write_page(page, n, _page_lines(n)[:20])
            shot = text_png(f"From: {PARENT}\nTo: school {n}\nCall me on {PHONE}\n"
                            f"about {STUDENT} please", 900, 360, (30, 30), 40)
            page.insert_image(fitz.Rect(60, 430, 460, 590), stream=shot)
            stream = None if logo else text_png("Dummy Primary School", 700, 90, (20, 20), 44)
            logo = page.insert_image(fitz.Rect(60, 700, 410, 745), stream=stream, xref=logo)
        doc.save(str(path))


def _form(path: Path) -> None:
    with fitz.open() as doc:
        page = doc.new_page()
        _write_page(page, 1, _page_lines(1)[:18])
        for i, (name, value) in enumerate([("student", STUDENT), ("parent", PARENT),
                                           ("notes", "Enjoys reading in class")]):
            box = fitz.Widget()
            box.field_type = fitz.PDF_WIDGET_TYPE_TEXT
            box.field_name, box.field_value = name, value
            box.rect = fitz.Rect(60, 420 + 40 * i, 350, 445 + 40 * i)
            page.add_widget(box)
        doc.save(str(path))


CORPUS = {
    "text-10p": _text_report,
    "scan-10p-300dpi": lambda p: _scan(p, 10, 300),
    "scan-3p-600dpi": lambda p: _scan(p, 3, 600),
    "mixed-6p": _mixed,
    "form-1p": _form,
    "rotated-scan-2p": lambda p: _scan(p, 2, 300, turn=90),
}


# ── Fingerprints ──────────────────────────────────────────────────────────

def sha(value) -> str:
    if not isinstance(value, bytes):
        value = json.dumps(value, sort_keys=True, default=str).encode()
    return hashlib.sha256(value).hexdigest()


class OcrRecorder:
    """
    What Tesseract answered for each picture it was shown.

    Keyed by the picture's own pixels, not by the order of the calls, so that
    reading pages side by side compares equal to reading them one by one.
    """

    def __init__(self):
        self.seen = {}
        self._lock = threading.Lock()

    def __enter__(self):
        self._real = {n: getattr(pytesseract, n) for n in ("image_to_data", "image_to_string")}
        for name, real in self._real.items():
            setattr(pytesseract, name, self._wrap(name, real))
        return self

    def __exit__(self, *exc):
        for name, real in self._real.items():
            setattr(pytesseract, name, real)

    def _wrap(self, name, real):
        def call(image, *args, **kwargs):
            pixels = image.convert("RGB")
            key = f"{name} {image.size} {hashlib.sha256(pixels.tobytes()).hexdigest()[:16]}"
            answer = real(image, *args, **kwargs)
            with self._lock:
                self.seen.setdefault(key, set()).add(sha(answer))
            return answer
        return call

    def fingerprints(self) -> dict:
        return {k: sorted(v) for k, v in sorted(self.seen.items())}


def text_prints(text_data: dict) -> dict:
    prints = {
        f"page {n}": sha([p["text"], p.get("image_text", ""), p["method"], p["confidence"]])
        for n, p in text_data["pages"].items()}
    prints["page lists"] = sha([text_data[k] for k in (
        "total_pages", "ocr_pages", "unread_pages", "unread_image_pages")])
    return prints


def match_print(matches) -> str:
    return sha(sorted(
        [m.text, m.category, m.page_num, m.line_num, m.source, round(m.confidence, 3),
         [round(v, 1) for v in m.bbox] if m.bbox else None] for m in matches))


def pdf_prints(path: Path) -> dict:
    """Pixels as drawn, the text layer, and every stored picture's bytes."""
    prints = {}
    with fitz.open(str(path)) as doc:
        for page in doc:
            pix = page.get_pixmap(dpi=RENDER_DPI)
            prints[f"page {page.number + 1} pixels"] = sha(pix.samples)
            prints[f"page {page.number + 1} text"] = sha(page.get_text())
            prints[f"page {page.number + 1} images"] = sha(sorted(
                sha(doc.extract_image(i[0])["image"]) for i in page.get_images(full=True)))
    return prints


# ── One document, once ────────────────────────────────────────────────────

def timed(times: dict, stage: str, call):
    def run(*args, **kwargs):
        start = time.perf_counter()
        try:
            return call(*args, **kwargs)
        finally:
            times[stage] = times.get(stage, 0) + time.perf_counter() - start
    return run


def run_document(pdf: Path, detector: DetectionService, extract, out: Path):
    """Returns (seconds per stage, fingerprints)."""
    times, prints = {}, {}
    detector._extractor.extract_text_from_pdf = timed(times, "extract", extract)
    start = time.perf_counter()
    found = detector.detect_all([pdf])
    times["detect"] = time.perf_counter() - start - times["extract"]
    if found.failed_documents:
        raise RuntimeError(f"detection failed: {found.failed_documents}")
    pii = found.pii_by_document[pdf]
    prints["text"] = text_prints(pii.text_data)
    prints["matches"] = match_print(pii.matches)
    prints["match count"] = len(pii.matches)

    run = dict(
        folder_path=pdf.parent, student_name=STUDENT, parent_names=[PARENT], documents=[pdf],
        detected_pii={pdf: {"matches": pii.matches, "text_data": pii.text_data}},
        user_selections={f"{pdf}_{i}": True for i in range(len(pii.matches))})

    service = RedactionService()
    redactor = service._redactor
    for stage, name in (("redact", "redact_pdf"), ("verify ocr", "verify_redaction_ocr"),
                        ("verify residue", "verify_no_hidden_residue")):
        setattr(redactor, name, timed(times, stage, getattr(redactor, name)))
    # A progress callback, as the app always passes one.
    result = service.execute(
        RedactionRequest(custom_output_path=out / "redacted", **run),
        on_progress=lambda *a: None).document_results[0]
    copy = result.output_path or result.quarantine_path
    verify = timed(times, "verify text", redactor.verify_redaction)
    prints["verifiers"] = {
        "result": [result.success, result.not_fully_checked, result.error_message,
                   result.verification_failures, result.ocr_warnings, copy and copy.name],
        "text layer": sha([verify(copy, t) for t in sorted({m.text for m in pii.matches})])
        if copy else None}
    if copy:
        prints["redacted"] = pdf_prints(copy)

    start = time.perf_counter()
    clean = DeidentificationService().execute(
        DeidentifyRequest(custom_output_path=out / "clean", **run)).document_results[0]
    times["de-identify"] = time.perf_counter() - start
    copy = clean.output_path or clean.quarantine_path
    prints["de-identified"] = {
        "text": sha(copy.read_bytes()) if copy else None,
        "result": [clean.success, clean.items_replaced, clean.verification_failures,
                   sha(clean.leftover_name_warnings), copy and copy.name]}
    return times, prints


def failing_print(pdf: Path) -> dict:
    """
    What the verifiers say about a document nobody has redacted. The runs above
    normally pass, and a pass has no detail that could show a change.
    """
    words = [w for name in (STUDENT, PARENT) for w in name.split()] + [PHONE, EMAIL]
    tool = RedactionService()._redactor
    ocr, residue = tool.verify_redaction_ocr(pdf, words), tool.verify_no_hidden_residue(pdf, words)
    return {"passed": [ocr[0], residue[0]], "failures": [len(ocr[1]), len(residue[1])],
            "messages": sha([ocr[1], residue[1]])}


def flat(value, prefix="") -> dict:
    if isinstance(value, dict):
        return {k: v for key, item in value.items()
                for k, v in flat(item, f"{prefix}{key} / ").items()}
    return {prefix[:-3]: value}


def differences(before: dict, after: dict) -> list:
    # Through JSON, so that a tuple or a number key equals its saved form.
    a, b = (flat(json.loads(json.dumps(x, default=str))) for x in (before, after))
    return sorted(k for k in a.keys() | b.keys() if a.get(k, "missing") != b.get(k, "missing"))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--runs", type=int, default=5, help="timed runs; the best is kept")
    ap.add_argument("--only", nargs="*", choices=list(CORPUS), help="just these documents")
    ap.add_argument("--json", type=Path, help="write everything here")
    ap.add_argument("--compare", type=Path, help="an earlier --json to compare with")
    args = ap.parse_args()

    detector = DetectionService(student_name=STUDENT, parent_names=[PARENT], require_ner=True)
    if not detector._extractor.tesseract_available:
        print("STOPPED: Tesseract is not installed.")
        return 2
    extract = detector._extractor.extract_text_from_pdf

    names = args.only or list(CORPUS)
    prints, runs, problems = {}, {n: [] for n in names}, []
    work = Path(tempfile.mkdtemp(prefix="redaction-bench-"))
    try:
        for name in names:
            folder = work / name
            folder.mkdir()
            pdf = folder / f"{name}.pdf"
            CORPUS[name](pdf)
            # Untimed: warms the caches and records every OCR answer.
            with OcrRecorder() as ocr:
                _, prints[name] = run_document(pdf, detector, extract, folder / "out-0")
            for n in range(1, args.runs + 1):
                times, again = run_document(pdf, detector, extract, folder / f"out-{n}")
                runs[name].append(times)
                problems += [f"NOT STABLE between runs: {name} / {d}"
                             for d in differences(prints[name], again)]
            prints[name]["ocr"] = ocr.fingerprints()
            prints[name]["not redacted"] = failing_print(pdf)
            print(f"  {name} done", flush=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)

    best = {n: {s: min(r.get(s, 0) for r in rs) for s in STAGES} | {
        "TOTAL": min(sum(r.values()) for r in rs)} for n, rs in runs.items() if rs}
    if best:
        print(f"\nBest of {args.runs}, seconds (load average {os.getloadavg()[0]:.0f})"
              if hasattr(os, "getloadavg") else f"\nBest of {args.runs}, seconds")
        print(f"{'':18}" + "".join(f"{s:>15}" for s in STAGES + ["TOTAL"]))
        for name, row in best.items():
            print(f"{name:18}" + "".join(f"{row[s]:15.2f}" for s in STAGES + ["TOTAL"]))

    print("\nFingerprints (SHA-256 of each group; --json has every one)")
    for name, groups in prints.items():
        for group, value in groups.items():
            print(f"  {name:18}{group:15}{len(flat(value)):4} values  {sha(value)[:16]}")

    data = {"runs": args.runs, "best": best, "times": runs, "fingerprints": prints}
    if args.json:
        args.json.write_text(json.dumps(data, indent=1, default=str))
    if args.compare:
        before = json.loads(args.compare.read_text())["fingerprints"]
        before = {k: v for k, v in before.items() if k in names}
        diffs = differences(before, prints)
        problems += [f"DIFFERS from {args.compare.name}: {d}" for d in diffs]
        if not diffs:
            print(f"\nSAME: all {len(flat(prints))} fingerprint values equal {args.compare.name}")
    for p in problems:
        print(p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
