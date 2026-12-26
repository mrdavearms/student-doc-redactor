"""Documents for scripts/app_drive.mjs, and the check of what the app made of them.

    app_drive_files.py make <folder>    made-up documents, never real ones
    app_drive_files.py check <folder>   exit 1 if a name is readable in an output
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fitz  # noqa: E402

from verify_e2e import build_folder, ocr_pdf, visible_names  # noqa: E402

LONG = "Individual education plan and allied health summary for the second semester review meeting"


def make(folder: Path) -> None:
    everyday, awkward, nothing = (folder / n for n in ("everyday", "awkward", "nothing"))
    for f in (everyday, awkward, nothing):
        f.mkdir(parents=True)
    build_folder(everyday, True)

    doc = fitz.open()
    for n in range(6):
        doc.new_page().insert_text((72, 72), "\n".join(
            [f"Student: Mei Li, page {n + 1}"] +
            [f"Mei Li met Grace Young and Teacher {c}{'aeiou'[n % 5]}rrin on 0412 345 6{n}{i}."
             for i, c in enumerate("BDFGHKLM")]))
    doc.save(str(awkward / f"{LONG}.pdf"))
    doc.save(str(awkward / "locked.pdf"), encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y")
    doc.close()
    (awkward / "damaged.pdf").write_bytes(b"%PDF-1.4 not really a PDF")
    (awkward / "photo.jpg").write_bytes(b"not looked at")

    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "the weather was fine and the garden grew well.")
    doc.save(str(nothing / "garden.pdf"))
    doc.close()


def check(folder: Path) -> int:
    pdfs = list(folder.rglob("*_redacted.pdf"))
    texts = list(folder.rglob("*_deidentified.txt"))
    bad = [str(p) for p in folder.rglob("*.UNVERIFIED.*")]
    for p in pdfs:
        with fitz.open(str(p)) as doc:
            layer = "\n".join(page.get_text() for page in doc)
        shown = visible_names(layer) + visible_names(ocr_pdf(p))
        print(p.name, "shows", shown or "no names")
        bad += [p.name] if shown else []
    for p in texts:
        shown = visible_names(p.read_text(encoding="utf-8"))
        print(p.name, "shows", shown or "no names")
        bad += [p.name] if shown else []
    if len(pdfs) < 3 or len(texts) < 2:
        bad.append(f"too few outputs: {len(pdfs)} PDFs and {len(texts)} texts")
    print("FAILED: " + "; ".join(bad) if bad else "PASSED")
    return 1 if bad else 0


if __name__ == "__main__":
    command, where = sys.argv[1], Path(sys.argv[2]).resolve()
    sys.exit(make(where) if command == "make" else check(where))
