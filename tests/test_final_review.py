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
    ('Medicare\u200b2123\u200b45670 1 seen', '212345670 1'),
    ('CRN\u200b123\u200b 456\u200b 789A seen', '123 456 789A'), ('Ph\u200b0412 345 678', '0412 345 678'), ('Ph 0412\u200b345\u200b678', '0412345678')])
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


@pytest.mark.parametrize('action', [
    '<</S/Launch/Win<</F(Quillfeather.exe)/P(Quillfeather)>>>>', '<</JS(Quillfeather)>>',
    '<</S/GoToR/F<</F(ok.pdf)/Desc(Quillfeather)>>/D[0/Fit]>>'])
def test_only_plain_links_are_kept(tmp_path, action):
    def build(doc):
        page = doc.new_page()
        page.insert_text((50, 80), 'See the report.')
        page.insert_link({'from': fitz.Rect(50, 60, 150, 90), 'kind': fitz.LINK_URI, 'uri': 'https://x.example/ok'})
        doc.xref_set_key(page.annot_xrefs()[0][0], 'A', action)
        note = page.add_text_annot((50, 50), 'Fine')
        doc.xref_set_key(note.xref, 'A', '<</S/URI/URI(https://x.example/Quillfeather)>>')
    _, target = redact(tmp_path, build, ['Quillfeather'])
    with fitz.open(target) as doc:
        assert [o for o in (doc.xref_object(x) for x in range(1, doc.xref_length())) if 'Quillfeather' in o] == []


def test_where_a_bookmark_goes_holds_no_name(tmp_path):
    def build(doc):
        doc.new_page().insert_text((50, 80), 'See the report.')
        doc.new_page().insert_text((50, 80), 'More of it.')
        doc.set_toc([[1, t, 1] for t in ('One', 'Two', 'Three', 'Four')] + [[1, 'Last', 2]])
        one, two, three, four, _ = doc.get_outline_xrefs()
        for xref, action in ((one, '<</S/URI/URI(https://x.example/Quill%66eather)>>'),
                             (two, '<</S/JavaScript/JS(Quillfeather)>>'),
                             (three, '<</S/URI/URI(https://x.example/ok)/Next<</S/JavaScript/JS(Quillfeather)>>>>')):
            doc.xref_set_key(xref, 'Dest', 'null')
            doc.xref_set_key(xref, 'A', action)
        doc.xref_set_key(four, 'Dest', '(Quillfeather)')
    redactor, target = redact(tmp_path, build, ['Quillfeather'])
    with fitz.open(target) as doc:
        everything = [doc.xref_object(x) for x in range(1, doc.xref_length())]
        assert [o for o in everything if 'Quillfeather' in o or 'Quill%66eather' in o] == []
        assert any('https://x.example/ok' in o for o in everything)
        assert [e[1:3] for e in doc.get_toc()][-1] == ['Last', 2] and len(doc.get_toc()) == 5
    assert not redactor.verify_text_layer(tmp_path / 'in.pdf', ['Quillfeather'])[0]


# ── What a fresh reviewer found in the fixes above ──────────────────────

@pytest.mark.parametrize('text, value', [
    ('Date of Birth\u200b12/03/2012', '12/03/2012'), ('Student\u200bABC1234', 'ABC1234'),
    ('ABC1234\u200bABC1235', 'ABC1235'), ('a@example.com\u200bb@example.com', 'b@example.com')])
def test_a_detail_straight_after_an_unseen_character_is_offered(text, value):
    assert value in found(text)


@pytest.mark.parametrize('text', [
    'Assessed 15-04-2023\n2024 results follow', 'Term 03 2023\n2024 plan', 'Review 07-2024\n2025 goals',
    'Hours 04 1200\n1300 1400', 'Year 9 English\nCourt Report\nACT 2024', 'Room 4 Reading\nPlace Value\nVIC 2024',
    'Room 4 @ the.library', 'Meet 5.30 @ school.hall', 'Follow us\n@school.vic'])
def test_ordinary_lines_are_not_joined_into_a_detail(text):
    detector = PIIDetector(NAME)
    assert detector._detect_cut_details(text, 1) == []


def test_a_word_above_an_email_is_not_part_of_it():
    assert found('Parent-\njo@example.com') == {'jo@example.com'}


@pytest.mark.parametrize('uri, kept', [('https://x.example/ok', True), ('https://x.example/Quillfeather', False)])
def test_a_link_written_inside_the_page_itself(tmp_path, uri, kept):
    def build(doc):
        page = doc.new_page()
        page.insert_text((50, 80), 'See the report by Quillfeather.')
        doc.xref_set_key(page.xref, 'Annots',
                         f'[<</Type/Annot/Subtype/Link/Rect[50 700 150 730]/A<</S/URI/URI({uri})>>>>]')
    redactor, target = redact(tmp_path, build, ['Quillfeather'])
    with fitz.open(target) as doc:
        assert [l.get('uri') for l in doc[0].get_links()] == ([uri] if kept else [])
        assert not any('Quillfeather' in doc.xref_object(x) for x in range(1, doc.xref_length()))


@pytest.mark.parametrize('own_object', [True, False])
def test_layers_can_still_be_switched(tmp_path, own_object):
    def build(doc):
        doc.new_page().insert_text((50, 80), 'See the report.')
        layer = doc.add_ocg('Quillfeather layer')
        catalog = doc.pdf_catalog()
        settings = (f'<</OCGs[{layer} 0 R]/Configs[<</Name(Quillfeather b)>>]'
                    f'/D<</Name(Quillfeather c)/ON[{layer} 0 R]/Order[(Quillfeather d)[{layer} 0 R]]>>>>')
        if own_object:
            xref = doc.get_new_xref()
            doc.update_object(xref, settings)
            settings = f'{xref} 0 R'
        doc.xref_set_key(catalog, 'OCProperties', settings)
        doc.xref_set_key(catalog, 'URI', '<</Base(https://x.example/Quillfeather/)>>')
        doc.xref_set_key(catalog, 'Collection', '<</D(Quillfeather)>>')
    _, target = redact(tmp_path, build, ['Quillfeather'])
    with fitz.open(target) as doc:
        assert not any('Quillfeather' in doc.xref_object(x) for x in range(1, doc.xref_length()))
        assert len(doc.layer_ui_configs()) == 1


def test_what_a_link_says_on_hover_holds_no_name(tmp_path):
    def build(doc):
        page = doc.new_page()
        page.insert_text((50, 80), 'See the report.')
        page.insert_link({'from': fitz.Rect(50, 60, 150, 90), 'kind': fitz.LINK_URI, 'uri': 'https://x.example/ok'})
        for key in ('T', 'TU'):
            doc.xref_set_key(page.annot_xrefs()[0][0], key, '(Quillfeather)')
    _, target = redact(tmp_path, build, ['Quillfeather'])
    with fitz.open(target) as doc:
        assert not any('Quillfeather' in doc.xref_object(x) for x in range(1, doc.xref_length()))


# ── What the security check found in those ──────────────────────────────

def test_nothing_keeps_the_hidden_description_of_the_text(tmp_path):
    def build(doc):
        page = doc.new_page()
        page.insert_text((50, 80), 'See the report.')
        doc.set_toc([[1, 'One', 1], [1, 'Two', 1]])
        page.insert_link({'from': fitz.Rect(50, 60, 150, 90), 'kind': fitz.LINK_URI, 'uri': 'https://x.example/ok'})
        described = doc.get_new_xref()
        doc.update_object(described, '<</Type/StructElem/S/P/ActualText(Quillfeather)>>')
        one, two = doc.get_outline_xrefs()
        doc.xref_set_key(one, 'SE', f'{described} 0 R')
        doc.xref_set_key(two, 'Dest', 'null')
        go = f'<</S/GoTo/D[{page.xref} 0 R/Fit]/SD[{described} 0 R/Fit]>>'
        doc.xref_set_key(two, 'A', go)
        doc.xref_set_key(page.annot_xrefs()[0][0], 'A', go)
    _, target = redact(tmp_path, build, ['Quillfeather'])
    with fitz.open(target) as doc:
        assert not any('Quillfeather' in doc.xref_object(x) for x in range(1, doc.xref_length()))
        assert len(doc.get_toc()) == 2 and len(doc[0].get_links()) == 1


@pytest.mark.parametrize('text, value', [
    ('Medicare 2123 45670 1\u00b2 seen', '2123 45670 1'), ('Medicare 5\u200b2123 45670 1 seen', '2123 45670 1'),
    ('Mail zq.home@\nschool.academy today', 'zq.home@school.academy'),
    ('Mail zq.home@exam-\nple.school today', 'zq.home@exam-ple.school'),
    ('Home/work 1/0412 345\n678', '0412 345 678'), ('Ext 5-0412 345\n678', '0412 345 678'),
    ('Phone: 03 2012\n3456', '03 2012 3456')])
def test_these_details_are_still_offered(text, value):
    assert value in found(text)


# ── What the second look found ─────────────────────────────────────────

@pytest.mark.parametrize('settings, shown', [
    ('/ON[{0} 0 R {2} 0 R]/OFF[{1} 0 R]', [True, False, True]),
    ('/BaseState/OFF/ON[{0} 0 R]', [True, False, False])])
def test_each_layer_stays_on_or_off(tmp_path, settings, shown):
    words = ['Apple', 'Banana', 'Cherry']

    def build(doc):
        page = doc.new_page()
        layers = [doc.add_ocg('Same name', on=True) for _ in words]
        for y, (word, layer) in enumerate(zip(words, layers)):
            page.insert_text((50, 80 + 60 * y), word, fontsize=30, oc=layer)
        doc.xref_set_key(doc.pdf_catalog(), 'OCProperties',
                         f"<</OCGs[{' '.join(f'{x} 0 R' for x in layers)}]/D<<{settings.format(*layers)}>>>>")
    _, target = redact(tmp_path, build, ['Quillfeather'])
    with fitz.open(target) as doc:
        dark = [any(b < 128 for b in doc[0].get_pixmap(
            clip=fitz.Rect(40, 45 + 60 * y, 250, 95 + 60 * y), colorspace=fitz.csGRAY).samples) for y in range(3)]
    assert dark == shown


@pytest.mark.parametrize('text, value', [
    ('Home 03 9123\n4567 0412 345 678', '03 9123 4567'), ('Ring 03 2012\n3456', '03 2012 3456'),
    ('Lives at 45 Brown\nPlace Kew VIC 3101', '45 Brown Place Kew VIC 3101'),
    ('DOB: 15\u201104\u20112012', '15-04-2012'), ('DOB: 15\u00ad04\u00ad2012', '15-04-2012')])
def test_these_too_are_offered(text, value):
    assert value in found(text)


@pytest.mark.parametrize('hyphen', ['\u2011', '\u00ad', '\u2010'])
def test_a_date_with_an_unusual_hyphen_is_removed(hyphen):
    out, _ = clean(f'DOB: 15{hyphen}04{hyphen}2012 today')
    assert not any(c.isdigit() for c in out), out


def test_a_date_with_soft_hyphens_is_not_a_phone_number():
    assert not PIIDetector(NAME)._detect_cut_details('Assessed 15-04-2023\n2024 on', 1)
    assert not any(m.category == 'Phone number' for m in
                   PIIDetector(NAME).detect_pii_in_text('Assessed 15\u00ad04\u00ad2023\n2024 on', 1))


def test_an_action_kept_apart_from_its_link_is_cleaned_properly(tmp_path):
    def build(doc):
        page = doc.new_page()
        page.insert_text((50, 80), 'See the report.')
        page.insert_link({'from': fitz.Rect(50, 60, 150, 90), 'kind': fitz.LINK_URI, 'uri': 'https://x.example/ok'})
        action = doc.get_new_xref()
        doc.update_object(action, '<</S/URI/URI(https://x.example/ok)/Next<</S/JavaScript/JS(Quillfeather)>>>>')
        doc.xref_set_key(page.annot_xrefs()[0][0], 'A', f'{action} 0 R')
    _, target = redact(tmp_path, build, ['Quillfeather'])
    with fitz.open(target) as doc:
        everything = ' '.join(doc.xref_object(x) for x in range(1, doc.xref_length()))
        assert 'Quillfeather' not in everything and 'replace me' not in everything
        assert doc[0].get_links()[0]['uri'] == 'https://x.example/ok'


def test_the_language_model_reads_only_the_lines_that_need_it_again():
    from types import SimpleNamespace
    from src.core.pii_orchestrator import PIIOrchestrator
    read = []
    orchestrator = PIIOrchestrator(NAME)
    orchestrator.presidio_analyzer = SimpleNamespace(analyze=lambda text, **_: read.append(text) or [])
    orchestrator.detect_pii_in_text('A plain line.\n' * 50 + 'The room is 45 m\u00b2 in all.', 1)
    assert sum(t.count('A plain line.') for t in read) == 50


@pytest.mark.parametrize('text, value', [
    ('Medicare 2123\u00ad45670\u00ad1 seen', '2123456701'), ('NDIS number 430\u00ad123\u00ad456 seen', '430123456'),
    ('CRN 123\u00ad456\u00ad789A seen', '123456789A'), ('Call 0412\u00ad345\u00ad678 now', '0412345678'),
    ('Lives at 45 Brown\nPlace Sydney NSW 2000', '45 Brown Place Sydney NSW 2000')])
def test_a_soft_hyphen_or_a_year_like_postcode_hides_nothing(text, value):
    assert value in found(text)


def test_ordinary_text_is_read_once():
    from src.core.document_text import for_detection
    assert len(for_detection('She said \u201cyes\u201d, Zo\u00eb\u2019s caf\u00e9 \u2013 2012\u20112013.')) == 1


@pytest.mark.parametrize('text, value', [
    ('Medicare 2123-45670-1 seen', '2123-45670-1'), ('NDIS number: 430-123-456 seen', '430-123-456'),
    ('ABN 12-345-678-901 seen', '12-345-678-901'), ('Lives at 12 Smith Street\nVale Park NSW 2010', '12 Smith Street Vale Park NSW 2010')])
def test_numbers_written_with_dashes_are_offered(text, value):
    assert value in found(text)


def test_dates_and_ranges_are_not_card_numbers():
    offered = found('Terms 2023-2024, pages 100-200-300, on 12-10-2023, code 2023-10-12.')
    assert not any(t.startswith(('2023-2', '100')) for t in offered), offered


@pytest.mark.parametrize('dash', '\u2012\u2013\u2014\u2015\u2212')
@pytest.mark.parametrize('text', ['Medicare 2123-45670-1', 'NDIS number: 430-123-456', 'ABN 12-345-678-901',
                                  'CRN 123-456-789A', 'Call 0412-345-678', 'DOB: 12-03-2015'])
def test_a_longer_dash_in_a_number_hides_nothing(text, dash):
    out, _ = clean(text.replace('-', dash))
    assert not any(c.isdigit() for c in out), out


def test_a_range_of_years_is_left_alone():
    assert not any(c.isdigit() for t in found('From 2019\u20132020 and pages 12\u201314, 85\u201390%.') for c in t)
