"""
"Li" and "LI" are two names, "Smith-Jones" and "Smith Jones" are one.

Redaction kept only the first of two spellings that differ in case, though a
two-letter name matches exactly as written (rule 7), and looked for a double
surname only with the hyphen or space it was selected with, though the checks
read both alike. The file was then set aside with nothing the teacher could
do, or passed with "LI" readable where OCR cannot see it.
"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

import pytest

from redactor import PDFRedactor
from test_redact_text_forms import _pdf, _run, _text, needs_tesseract


@needs_tesseract
class TestSpellingsThatDifferOnlyInCase:
    """"Li" and "LI" are two texts to every matcher (rule 7)."""

    def test_both_spellings_are_removed(self, tmp_path):
        pdf = _pdf(tmp_path / "r.pdf", ["Report for Li.", "LI attended."])
        result = _run(tmp_path, pdf, ["Li", "LI"])
        assert result.success, result.verification_failures
        assert "Li" not in _text(result.output_path)
        assert "LI" not in _text(result.output_path)

    @pytest.mark.parametrize("draw", [
        lambda p: p.insert_text((560, 400), "MEI LI", fontsize=12, rotate=90),
        lambda p: p.insert_text((60, 700), "MEI LI", fontsize=5, color=(.75, .75, .75)),
    ], ids=["sideways", "pale"])
    @pytest.mark.parametrize("selected", [["Mei Li", "Mei", "Li", "LI"], ["Mei Li", "Mei", "Li"]])
    def test_text_ocr_cannot_read(self, tmp_path, draw, selected):
        pdf = _pdf(tmp_path / "r.pdf", ["Report for Mei Li."], extra=draw)
        result = _run(tmp_path, pdf, selected)
        assert result.success, result.verification_failures
        text = _text(result.output_path)
        assert "LI" not in text and "MEI" not in text and "Li" not in text

    def test_the_text_check_sees_what_ocr_cannot(self, tmp_path):
        pdf = _pdf(tmp_path / "r.pdf", [], extra=lambda p: p.insert_text(
            (60, 700), "LI", fontsize=5, color=(.9, .9, .9)))
        assert PDFRedactor().verify_text_layer(pdf, ["LI"])[0] is False
        assert PDFRedactor().verify_text_layer(pdf, ["Li"])[0] is True


HYPHENS = [("Smith-Jones", "Smith Jones"), ("Smith Jones", "Smith-Jones"),
           ("Smith-Jones", "Smith - Jones"), ("Smith Jones", "Smith\u2010Jones")]


@needs_tesseract
class TestHyphenOrSpace:

    @pytest.mark.parametrize("selected,written", HYPHENS)
    def test_on_a_text_page(self, tmp_path, selected, written):
        pdf = _pdf(tmp_path / "r.pdf", [f"Report for Ann {written} today."])
        result = _run(tmp_path, pdf, [selected])
        assert result.success, result.verification_failures
        text = _text(result.output_path)
        assert "Jones" not in text and "Ann" in text and "today" in text

    def test_across_a_line_break(self, tmp_path):
        pdf = _pdf(tmp_path / "r.pdf", ["Report for Ann Smith-", "Jones today."])
        result = _run(tmp_path, pdf, ["Smith Jones"])
        assert result.success, result.verification_failures
        assert "Jones" not in _text(result.output_path)
        assert "Report for Ann" in _text(result.output_path)

    @pytest.mark.parametrize("selected,written", HYPHENS[:2])
    def test_on_a_scanned_page(self, tmp_path, selected, written):
        from security_fixtures import make_image_only_pdf, text_png
        pdf = tmp_path / "scan.pdf"
        make_image_only_pdf(pdf, text_png(f"Report for Ann {written} today."))
        result = _run(tmp_path, pdf, [selected])
        assert result.success, result.verification_failures
