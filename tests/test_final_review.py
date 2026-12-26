"""Faults the last independent review found, each through the stage it was in."""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

import time
from pathlib import Path

import fitz
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from src.core.pii_detector import PIIDetector
from src.core.redactor import PDFRedactor, RedactionItem, may_be_spelt_out
from src.core.text_deidentifier import verify_deidentified
from src.core.text_extractor import TextExtractor

client = TestClient(app)
NAME = 'Zachary Quillfeather'


def found(text, **names):
    detector = PIIDetector(names.pop('student', NAME), **names)
    return {m.text for m in detector.detect_pii_in_text(text, 1)}


def clean(text, mode='deidentify', student=NAME):
    names = {'student_name': student, 'parent_names': [], 'family_names': [], 'organisation_names': []}
    matches = client.post('/api/text/detect', json={'text': text, **names}).json()
    rows = matches['documents'][0]['matches']
    reply = client.post('/api/text/clean', json={
        'mode': mode, **names, 'selected_keys': [f'<pasted-text>_{i}' for i in range(len(rows))]})
    assert reply.status_code == 200, reply.text
    return reply.json()['text'], [r['text'] for r in rows]


def redact(tmp_path, build, texts):
    source, target = tmp_path / 'in.pdf', tmp_path / 'out.pdf'
    with fitz.open() as doc:
        build(doc)
        doc.save(source)
    redactor = PDFRedactor()
    ok, message = redactor.redact_pdf(source, target, [
        RedactionItem(page_num=1, text=t, bbox=None) for t in texts])
    assert ok, message
    return redactor, target


# ── 1. A name with something unseen inside it ───────────────────────────

@pytest.mark.parametrize('cut', ['\u00ad\n', '\u00ad \n', '\u200b\u00ad\n', '\u200b', '\u00ad', '\u2060'])
def test_a_name_with_something_unseen_in_it_is_offered(cut):
    assert 'Quillfeather' in found(f'The reading of Quill{cut}feather was good.')
    assert 'Quillfeather' in found(f'The reading of Quill{cut}feather was good.',
                                   student='Ann Zorro', family_names=['Quillfeather'])


def test_an_unseen_character_ends_a_word():
    assert 'Quillfeather' in found('today\u200bQuillfeather came')


def test_lines_after_a_soft_hyphen_keep_their_number():
    hits = PIIDetector('Ann Zorro').detect_pii_in_text('hyphen\u00ad\nated\nZorro', 1)
    assert {m.line_num for m in hits if m.text == 'Zorro'} == {3}


@pytest.mark.parametrize('mode', ['redact', 'deidentify'])
def test_no_name_is_rejoined_in_the_output(mode):
    out, _ = clean('Zachary is here. The reading of Quill\u00ad\nfeather was good.', mode)
    assert 'feather' not in out and 'Quill' not in out


# ── 2. An email address over two lines ──────────────────────────────────

EMAIL = 'zq.home@example.com'
CUTS = ['zq.home@\nexample.com', 'zq.home\n@example.com', 'zq.home@exam-\nple.com',
        'zq.home@example.\ncom', 'zq.home @ example.com', 'zq.ho-\nme@example.com']


@pytest.mark.parametrize('cut', CUTS)
def test_a_cut_email_is_offered_and_removed(cut):
    out, rows = clean(f'Please mail {cut} today')
    assert any('@' in r for r in rows), rows
    assert 'home' not in out and 'ple' not in out.replace('Please', ''), out
    assert out.startswith('Please mail') and out.endswith('today')


@pytest.mark.parametrize('cut', CUTS)
def test_the_checks_see_a_cut_email(cut):
    assert verify_deidentified(f'Mail {cut} today', [EMAIL]) == [EMAIL]


def test_a_cut_email_in_a_pdf(tmp_path):
    redactor, target = redact(tmp_path, lambda d: d.new_page().insert_text(
        (50, 80), ['Mail zq.home@', 'example.com today']), [EMAIL])
    text = fitz.open(target)[0].get_text()
    assert 'home' not in text and 'example' not in text and 'today' in text
    assert redactor.verify_text_layer(target, [EMAIL])[0]


@pytest.mark.parametrize('text', ['Meet you @ example.com', 'Marked @\nthe end. Then more.', 'a@b\nnext line.'])
def test_an_at_sign_alone_is_not_an_email(text):
    assert not any('@' in t for t in found(text))


# ── 3. Where a link goes ────────────────────────────────────────────────

@pytest.mark.parametrize('name, link', [
    ('Zoë', {'kind': fitz.LINK_URI, 'uri': 'https://x.example/Zo%C3%AB'}),
    ('Zoë', {'kind': fitz.LINK_URI, 'uri': 'mailto:Zo%C3%AB@x.example'}),
    ("O'Brien", {'kind': fitz.LINK_URI, 'uri': 'https://x.example/s/O%27Brien'}),
    (NAME, {'kind': fitz.LINK_URI, 'uri': 'https://x.example/?q=Zachary+Quillfeather'}),
    (NAME, {'kind': fitz.LINK_URI, 'uri': 'https://x.example/zachary_quillfeather.html'}),
    (NAME, {'kind': fitz.LINK_LAUNCH, 'file': 'C:/s/Zachary Quillfeather.pdf'}),
    (NAME, {'kind': fitz.LINK_GOTOR, 'file': 'Zachary Quillfeather 2.pdf', 'page': 0, 'to': fitz.Point(0, 0)}),
    (NAME, {'kind': fitz.LINK_NAMED, 'name': 'Zachary Quillfeather', 'nameddest': 'Zachary Quillfeather'}),
])
def test_a_link_to_a_name_goes_and_is_checked(tmp_path, name, link):
    def build(doc):
        page = doc.new_page()
        page.insert_text((50, 80), 'See the report.')
        page.insert_link({'from': fitz.Rect(50, 60, 150, 90), **link})
        page.insert_link({'from': fitz.Rect(50, 160, 150, 190), 'kind': fitz.LINK_URI, 'uri': 'https://x.example/ok'})
    redactor, target = redact(tmp_path, build, [name])
    with fitz.open(target) as doc:
        assert [l.get('uri') for l in doc[0].get_links()] == ['https://x.example/ok']
    assert redactor.verify_text_layer(target, [name])[0]
    assert not redactor.verify_text_layer(tmp_path / 'in.pdf', [name])[0]


# ── 4. Phone numbers and addresses over two lines ───────────────────────

@pytest.mark.parametrize('cut', ['0412 345\n678', '0412\n345 678', '+61 412\n345 678', '(03) 9123\n4567'])
def test_a_cut_phone_number_goes_whole(cut):
    out, _ = clean(f'Call {cut} today')
    assert not any(c.isdigit() for c in out), out


def test_a_nought_in_brackets_after_61():
    out, _ = clean('Call +61 (0)412 345 678 today')
    assert not any(c.isdigit() for c in out), out


def test_scores_down_a_column_are_not_a_phone_number():
    assert not any(c.isdigit() for t in found('Term 02\n2023 2024\n03\n1045 1050') for c in t)


@pytest.mark.parametrize('cut', ['45 Brown\nRoad, Kew VIC 3101', '45 Brown Road\nKew VIC 3101', '45 Brown Road\nKew\nVIC 3101'])
def test_a_cut_address_goes_whole(cut):
    out, _ = clean(f'Lives at {cut} now')
    assert not any(w in out for w in ('45', 'Brown', 'Road', 'Kew', '3101')), out


def test_a_year_level_above_a_street_is_not_part_of_the_address():
    assert not any('Year' in t or t.startswith('4') for t in found('In Year 4\nBrown Street School, Kew VIC 3101'))


# ── 5. Parts of the file no page shows ──────────────────────────────────

def test_unseen_parts_of_the_file_hold_no_name(tmp_path):
    def build(doc):
        page = doc.new_page()
        page.insert_text((50, 80), 'See the report.')
        note = page.add_text_annot((50, 50), 'Fine')
        page.insert_link({'from': fitz.Rect(50, 60, 150, 90), 'kind': fitz.LINK_URI, 'uri': 'https://x.example/ok'})
        doc.add_ocg('Quillfeather layer')
        doc.xref_set_key(note.xref, 'RC', '(Quillfeather rich)')
        doc.xref_set_key(note.xref, 'NM', '(Quillfeather id)')
        script = '<</S/JavaScript/JS(Quillfeather script)>>'
        doc.xref_set_key(page.xref, 'AA', f'<</O {script}>>')
        catalog = doc.pdf_catalog()
        doc.xref_set_key(catalog, 'OpenAction', script)
        doc.xref_set_key(catalog, 'AA', f'<</WC {script}>>')
        doc.xref_set_key(catalog, 'PageLabels', '<</Nums[0<</P(Quillfeather )/S/D>>]>>')
    _, target = redact(tmp_path, build, [NAME, 'Quillfeather'])
    with fitz.open(target) as doc:
        everything = [doc.xref_object(x) for x in range(1, doc.xref_length())]
        assert [o for o in everything if 'Quillfeather' in o] == []
        assert len(list(doc[0].annots())) == 1


# ── 6. Marks on a page that was read ────────────────────────────────────

@pytest.mark.parametrize('mark', ['add_strikeout_annot', 'add_underline_annot', 'add_squiggly_annot',
                                  'add_rect_annot', 'add_circle_annot', 'line'])
def test_a_line_through_a_word_does_not_make_the_page_unread(tmp_path, mark):
    with fitz.open() as doc:
        page = doc.new_page()
        for i in range(5):
            page.insert_text((50, 80 + 20 * i), 'An ordinary line of a typed report about reading.')
        area = fitz.Rect(50, 66, 100, 84)
        note = page.add_line_annot(area.tl, area.br) if mark == 'line' else getattr(page, mark)(area)
        note.set_info(content='Ask Quillfeather')
        note.update()
        doc.save(tmp_path / 'marked.pdf')
    result = TextExtractor().extract_text_from_pdf(tmp_path / 'marked.pdf')
    assert result['unread_image_pages'] == [] and result['unread_pages'] == []
    assert 'Quillfeather' in str(result['pages'])   # what the mark says is still read


# ── 8. A long run of spaced letters ─────────────────────────────────────

def test_a_long_run_of_spaced_letters_is_quick():
    started = time.monotonic()
    may_be_spelt_out(['Zorro'], 'Z  o  r  r  o  ' * 3300)
    assert time.monotonic() - started < 2


# ── What the security check found in the fixes above ────────────────────

@pytest.mark.parametrize('text, value', [
    ('Medicare\u200b2123 45670 1 seen', '2123 45670 1'), ('CRN\u200b123 456 789A seen', '123 456 789A'),
    ('Student ID\u200bABC1234 seen', 'ABC1234'), ('DOB\u200b12/03/2015 seen', '12/03/2015'),
    ('Ph\u200b0412 345 678', '0412 345 678'), ('Ph 0412\u200b345\u200b678', '0412345678')])
def test_an_unseen_character_beside_a_number_hides_nothing(text, value):
    assert value in found(text)


def test_a_name_only_the_language_model_found_is_offered_beside_an_unseen_character():
    from types import SimpleNamespace
    from src.core.pii_orchestrator import PIIOrchestrator
    text = 'Seen with Mia Holt today.\nBrought by\u200bHolt again.'
    orchestrator = PIIOrchestrator(NAME)
    orchestrator.presidio_analyzer = SimpleNamespace(analyze=lambda text, **_: [
        SimpleNamespace(entity_type='PERSON', start=10, end=18, score=0.85)])
    assert ('Holt', 2) in [(m.text, m.line_num) for m in orchestrator.detect_pii_in_text(text, 1)]


def test_nothing_offered_holds_an_unseen_character():
    assert not any('\u200b' in t for t in found('Parent:\u200bJane\u200bHolt of Kew\u200bPrimary School\u200b2'))


@pytest.mark.parametrize('key', ['Font', 'XObject'])
def test_a_box_that_draws_words_still_flags_the_page(tmp_path, key):
    with fitz.open() as doc:
        page = doc.new_page()
        for i in range(5):
            page.insert_text((50, 80 + 20 * i), 'An ordinary line of a typed report about reading.')
        note = page.add_rect_annot(fitz.Rect(50, 266, 200, 300))
        drawn = doc.get_new_xref()
        doc.update_object(drawn, '<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>')
        form = int(doc.xref_get_key(note.xref, 'AP/N')[1].split()[0])
        doc.xref_set_key(form, 'Resources', f'<</{key}<</F1 {drawn} 0 R>>>>')
        doc.save(tmp_path / 'box.pdf')
    result = TextExtractor().extract_text_from_pdf(tmp_path / 'box.pdf')
    assert result['unread_image_pages'] + result['unread_pages'] == [1]


def test_actions_behind_a_link_or_note_hold_no_name(tmp_path):
    script = '<</S/JavaScript/JS(Quillfeather script)>>'

    def build(doc):
        page = doc.new_page()
        page.insert_text((50, 80), 'See the report.')
        note = page.add_text_annot((50, 50), 'Fine')
        doc.xref_set_key(note.xref, 'AA', f'<</E {script}>>')
        for y in (100, 200, 300):
            page.insert_link({'from': fitz.Rect(50, y, 150, y + 30), 'kind': fitz.LINK_URI, 'uri': 'https://x.example/ok'})
        a, b, c = [x for x, kind, *_ in page.annot_xrefs() if kind == fitz.PDF_ANNOT_LINK]
        doc.xref_set_key(a, 'PA', '<</S/URI/URI(https://x.example/Quillfeather)>>')
        doc.xref_set_key(b, 'A', f'<</S/URI/URI(https://x.example/ok)/Next {script}>>')
        doc.xref_set_key(c, 'A', script)
    _, target = redact(tmp_path, build, ['Quillfeather'])
    with fitz.open(target) as doc:
        assert [o for o in (doc.xref_object(x) for x in range(1, doc.xref_length())) if 'Quillfeather' in o] == []
        assert [l['uri'] for l in doc[0].get_links() if l.get('uri')] == ['https://x.example/ok'] * 2
