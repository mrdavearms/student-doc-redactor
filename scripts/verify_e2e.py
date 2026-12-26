"""End-to-end check of the real backend on SYNTHETIC documents.

Used by the `verify` skill (.claude/skills/verify/SKILL.md). It starts the real
FastAPI backend with a session token, as Electron does, builds a folder of
made-up documents (a text-layer PDF, an image-only scan and, when LibreOffice
is present, a Word file), then runs both pathways through the real HTTP
endpoints:

    /api/folder/process -> /api/pii/detect -> /api/redact
                                           -> /api/deidentify

and checks the output with its own eyes: the text layer of every redacted PDF,
Tesseract OCR of every redacted page at 300 DPI, and every de-identified .txt.

Never point it at real documents. It makes its own in a temporary folder and
prints that folder so the output can be looked at afterwards.

Run:  venv/bin/python3.13 scripts/verify_e2e.py [--port 8799] [--keep] [--leak]
Exit: 0 passed, 1 a check failed, 2 could not run (backend or a tool missing).
--leak unticks every student-name item, so a run with it MUST exit 1: that
proves the checks can still see a name, rather than passing on anything.
"""
import argparse
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tests"))
sys.path.insert(0, str(REPO / "src" / "core"))

import fitz  # noqa: E402
import httpx  # noqa: E402

from security_fixtures import text_png, make_image_only_pdf  # noqa: E402

# Made-up people. "Li" is a two-letter surname (rule 7); "Grace Young" are
# both ordinary words (rule 7a), so the lowercase "grace" and "young" in the
# prose must survive while the capitalised names must not.
STUDENT = "Mei Li"
PARENT = "Grace Young"
NAME_WORDS = ["Mei", "Li", "Grace", "Young"]
PHONE = "0412 345 678"
EMAIL = "grace.young@example.com"
MUST_SURVIVE = ["young", "grace", "reading"]

TEXT_PAGE = (
    f"Student: {STUDENT}\n"
    f"Parent/Guardian: {PARENT}\n"
    f"Phone: {PHONE}\n"
    f"Email: {EMAIL}\n"
    "\n"
    f"{STUDENT} is in Year 4. Mr Li attended the meeting.\n"
    "Like many young people, she shows grace under pressure.\n"
    "Her reading has improved this term.\n"
)
SCAN_TEXT = f"Assessment for {STUDENT}"


def log(msg: str) -> None:
    print(msg, flush=True)


def free_port(preferred: int) -> int:
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", preferred)) != 0:
            return preferred
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def build_folder(folder: Path, with_word: bool) -> list:
    made = []
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), TEXT_PAGE, fontsize=12)
    doc.save(str(folder / "report.pdf"))
    doc.close()
    made.append("report.pdf (text layer)")

    make_image_only_pdf(folder / "scan.pdf", text_png(SCAN_TEXT, at=(150, 300), font_size=56))
    made.append("scan.pdf (image only)")

    if with_word:
        import docx
        d = docx.Document()
        for line in TEXT_PAGE.splitlines():
            d.add_paragraph(line)
        d.save(str(folder / "notes.docx"))
        made.append("notes.docx (Word, converted by LibreOffice)")
    return made


def visible_names(text: str) -> list:
    """Name words still readable, using the app's own case rules (7 and 7a)."""
    from case_rules import case_allows
    found = []
    for word in NAME_WORDS:
        for m in re.finditer(rf"\b{re.escape(word)}\b", text, re.IGNORECASE):
            if case_allows(word, m.group(0)) and (len(word) > 2 or m.group(0) == word):
                found.append(m.group(0))
                break
    for literal in (PHONE, EMAIL):
        if literal.lower() in text.lower():
            found.append(literal)
    return found


def check_flags(step: str, results: list) -> list:
    """
    These documents are readable and every run gets a new folder, so nothing may
    be marked unread or left over. A missing field is a failure too.
    """
    return [f"{step} {r['document_name']}: {field} is {r.get(field)!r}, not False"
            for r in results
            for field in ("not_fully_checked", "stale_output_exists", "earlier_output_exists")
            if r.get(field) is not False]


def ocr_pdf(path: Path) -> str:
    import pytesseract
    from PIL import Image
    import io
    out = []
    with fitz.open(str(path)) as doc:
        for page in doc:
            pix = page.get_pixmap(dpi=300)
            img = Image.open(io.BytesIO(pix.tobytes("png")))
            out.append(pytesseract.image_to_string(img))
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8799)
    ap.add_argument("--keep", action="store_true", help="keep the temp folder even when every check passes")
    ap.add_argument("--leak", action="store_true",
                    help="self-test: untick every student-name item so the checks MUST fail")
    ap.add_argument("--no-word", action="store_true",
                    help="leave out the Word file: macOS may bring LibreOffice to the front while it converts")
    args = ap.parse_args()

    if not shutil.which("tesseract"):
        log("STOPPED: Tesseract is not installed, so the scanned page cannot be checked.")
        return 2
    with_word = not args.no_word and bool(shutil.which("soffice") or Path("/Applications/LibreOffice.app").exists())

    work = Path(tempfile.mkdtemp(prefix="redaction-verify-"))
    folder = work / "documents"
    folder.mkdir()
    made = build_folder(folder, with_word)
    log(f"Synthetic folder: {folder}")
    for m in made:
        log(f"  {m}")

    port = free_port(args.port)
    token = secrets.token_hex(16)
    env = dict(os.environ, REDACTION_API_TOKEN=token, REDACTION_TEMP_ROOT=str(work / "tmp"))
    (work / "tmp").mkdir()
    backend_log = open(work / "backend.log", "w")
    proc = subprocess.Popen(
        [str(REPO / "venv" / "bin" / "python3.13"), "-m", "uvicorn", "backend.main:app",
         "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(REPO), env=env, stdout=backend_log, stderr=subprocess.STDOUT,
    )
    base = f"http://127.0.0.1:{port}"
    failures = []
    try:
        started = time.time()
        while True:
            try:
                if httpx.get(f"{base}/api/health", timeout=2).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            if proc.poll() is not None or time.time() - started > 90:
                log(f"STOPPED: backend did not start. Log: {work / 'backend.log'}")
                return 2
            time.sleep(0.5)
        log(f"Backend up on port {port} in {time.time() - started:.0f}s")

        client = httpx.Client(base_url=base, headers={"X-Api-Token": token}, timeout=600)
        if httpx.post(f"{base}/api/folder/process", json={"folder_path": str(folder)}, timeout=10).status_code != 401:
            failures.append("a request without the session token was not refused with 401")

        conv = client.post("/api/folder/process", json={"folder_path": str(folder)}).raise_for_status().json()
        log(f"Conversion: {conv['processable_count']} of {conv['total_files']} processable, "
            f"{len(conv['converted_files'])} converted from Word, {conv['flagged_count']} flagged")
        if conv["flagged_count"]:
            failures.append(f"conversion flagged files: {conv['failed_conversions']}")
        # Same list the renderer sends (ConversionStatus.tsx).
        pdfs = conv["pdf_files"] + conv["converted_files"]

        names = {"student_name": STUDENT, "parent_names": [PARENT]}
        det = client.post("/api/pii/detect", json={"pdf_paths": pdfs, **names}).raise_for_status().json()
        keys = []
        for d in det["documents"]:
            cats = sorted({m["category"] for m in d["matches"]})
            log(f"Detected in {d['filename']}: {len(d['matches'])} items ({', '.join(cats)})"
                + (f", OCR pages {d['ocr_pages']}" if d["ocr_pages"] else ""))
            if d["unread_pages"] or d["not_fully_checked"]:
                failures.append(f"{d['filename']} has pages reported unread: {d['unread_pages']}")
            if not d["matches"]:
                failures.append(f"nothing detected in {d['filename']}")
            keys += [f"{d['path']}_{i}" for i, m in enumerate(d["matches"])
                     if not (args.leak and m["category"] == "Student name")]
        for f in det["failed_documents"]:
            failures.append(f"detection failed for {f['filename']}: {f['reason']}")

        # ── Redact pathway ──
        red = client.post("/api/redact", json={
            "folder_path": str(folder), "documents": pdfs, "detected_pii": {},
            "selected_keys": keys, "folder_action": "new", **names,
        }).raise_for_status().json()
        log(f"Redact: {red['successfully_redacted']} of {red['total_documents']} succeeded")
        failures += check_flags("redact", red["document_results"])
        for r in red["document_results"]:
            if not r["success"]:
                failures.append(f"redact {r['document_name']}: {r['error_message'] or r['verification_failures']}")
                continue
            out = Path(r["output_path"])
            with fitz.open(str(out)) as doc:
                layer = "\n".join(p.get_text() for p in doc)
            ocr = ocr_pdf(out)
            leak_layer, leak_ocr = visible_names(layer), visible_names(ocr)
            log(f"  {out.name}: {r['items_redacted']} redacted; text layer shows {leak_layer or 'no names'}; "
                f"OCR shows {leak_ocr or 'no names'}")
            if leak_layer or leak_ocr:
                failures.append(f"{out.name} still shows {sorted(set(leak_layer + leak_ocr))}")
            if out.name.startswith("report"):
                gone = [w for w in MUST_SURVIVE if not re.search(rf"\b{w}\b", layer)]
                if gone:
                    failures.append(f"{out.name} lost ordinary words {gone} (over-redaction, rule 7a)")
        if red["output_folder_holds_originals"]:
            failures.append("redacted folder reported as holding the originals")

        # ── De-identify pathway ──
        de = client.post("/api/deidentify", json={
            "folder_path": str(folder), "documents": pdfs, "selected_keys": keys,
            "folder_action": "new", **names,
        }).raise_for_status().json()
        log(f"De-identify: {de['successfully_deidentified']} of {de['total_documents']} succeeded")
        failures += check_flags("de-identify", de["document_results"])
        out_folder = Path(de["output_folder"])
        for r in de["document_results"]:
            if not r["success"]:
                failures.append(f"de-identify {r['document_name']}: {r['error_message'] or r['verification_failures']}")
                continue
            text = Path(r["output_path"]).read_text(encoding="utf-8")
            leak = visible_names(text)
            labels = sorted(set(re.findall(r"\[[A-Z][a-z]+(?: \d+)?\]", text)))
            log(f"  {Path(r['output_path']).name}: {r['items_replaced']} replaced; labels {labels}; "
                f"shows {leak or 'no names'}")
            if leak:
                failures.append(f"{Path(r['output_path']).name} still shows {leak}")
        key = Path(de["key_file_path"]) if de["key_file_path"] else None
        if key is None or not key.exists():
            failures.append("no de-identify key file was written")
        elif key.parent.resolve() == out_folder.resolve() or out_folder.resolve() in key.resolve().parents:
            failures.append("key file is inside the output folder (rule 43)")
        elif not key.name.startswith("DO-NOT-UPLOAD-name-key ") or key.name != de["key_file_name"]:
            failures.append(f"key file has an unexpected name: {key.name}")
        elif STUDENT not in key.read_text(encoding="utf-8"):
            failures.append("key file does not say who the labels stand for")
        for f in out_folder.rglob("*"):
            if f.is_file() and visible_names(f.name):
                failures.append(f"output filename shows a name: {f.name}")
        log_files = list(folder.glob("*log*.txt"))
        for lf in log_files:
            if "DE-IDENTIFICATION" in lf.read_text(encoding="utf-8", errors="ignore") and visible_names(lf.read_text()):
                failures.append(f"de-identify audit log {lf.name} contains a real name (rule 43)")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        backend_log.close()

    log("")
    if failures:
        log("FAILED:")
        for f in failures:
            log(f"  - {f}")
        log(f"Evidence kept in {work}")
        return 1
    log("PASSED: no name, phone or email readable in any redacted PDF (text layer and OCR) "
        "or de-identified text; ordinary words kept; key file beside the originals.")
    if args.keep:
        log(f"Evidence kept in {work}")
    else:
        shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
