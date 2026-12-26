"""Pasted text says when a selected name may stand in it letter by letter, and
the form label "Parent/Guardian" is not offered as somebody's name."""
import os
import sys
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src', 'core'))

from backend.main import PASTE_KEY, app
from pii_orchestrator import PIIOrchestrator

client = TestClient(app)


def clean(text, mode, keep=lambda match: True):
    found = client.post('/api/text/detect', json={
        'text': text, 'student_name': 'Ann Zorro', 'parent_names': [],
        'family_names': [], 'organisation_names': []}).json()['documents'][0]['matches']
    reply = client.post('/api/text/clean', json={
        'mode': mode, 'student_name': 'Ann Zorro', 'parent_names': [], 'family_names': [],
        'organisation_names': [],
        'selected_keys': [f'{PASTE_KEY}_{i}' for i, m in enumerate(found) if keep(m)]})
    assert reply.status_code == 200, reply.text
    return reply.json()


@pytest.mark.parametrize('mode', ['redact', 'deidentify'])
class TestPastedTextToCheckByEye:
    def test_letters_that_may_spell_a_name(self, mode):
        assert clean('Ann Zorro came.\nA N N B was late.', mode)['check_by_eye'] is True

    def test_an_ordinary_heading_is_quiet(self, mode):
        assert clean('Ann Zorro came.\nA N N U A L report.', mode)['check_by_eye'] is False

    def test_a_name_nobody_ticked_is_quiet(self, mode):
        reply = clean('Ann Zorro came.\nA N N B was late.', mode, keep=lambda m: False)
        assert reply['check_by_eye'] is False


def organisation_guess(text, label):
    """The orchestrator's answer when the language model calls `label` an organisation."""
    orchestrator = PIIOrchestrator('Ann Zorro')
    start = text.index(label)
    orchestrator.presidio_analyzer = SimpleNamespace(analyze=lambda **_: [SimpleNamespace(
        entity_type='ORGANIZATION', start=start, end=start + len(label), score=0.85)])
    return [m.text for m in orchestrator.detect_pii_in_text(text, 1)]


@pytest.mark.parametrize('label', ['Parent/Guardian', 'Parent / Guardian', 'Contact Details:'])
def test_a_form_label_is_not_an_organisation(label):
    assert label not in organisation_guess(f'{label} Mei Example', label)


@pytest.mark.parametrize('name', ['Example/Guardian', 'Banksia House'])
def test_an_organisation_is_still_offered(name):
    assert name in organisation_guess(f'Seen at {name} today', name)


def test_an_entered_organisation_made_of_label_words_is_still_offered():
    found = PIIOrchestrator('Ann Zorro', organisation_names=['Parent Contact']) \
        .detect_pii_in_text('Run by Parent Contact today', 1)
    assert 'Parent Contact' in [m.text for m in found]


def test_a_person_whose_surname_is_a_label_word_is_still_offered():
    text = 'Seen with John Parent today. Parent agreed.'
    orchestrator = PIIOrchestrator('Ann Zorro')
    start = text.index('John Parent')
    orchestrator.presidio_analyzer = SimpleNamespace(analyze=lambda **_: [SimpleNamespace(
        entity_type='PERSON', start=start, end=start + len('John Parent'), score=0.85)])
    assert 'Parent' in [m.text for m in orchestrator.detect_pii_in_text(text, 1)]


@pytest.mark.parametrize('mode', ['redact', 'deidentify'])
def test_a_name_added_by_hand_in_lowercase_is_looked_for_too(mode):
    client.post('/api/text/detect', json={
        'text': 'grace came.\ng r a c e b was late.', 'student_name': 'Ann Zorro',
        'parent_names': [], 'family_names': [], 'organisation_names': []})
    added = client.post('/api/pii/manual', json={
        'doc_path': PASTE_KEY, 'page_num': 1, 'text': 'grace', 'category': 'Manual'})
    assert added.status_code == 200, added.text
    reply = client.post('/api/text/clean', json={
        'mode': mode, 'student_name': 'Ann Zorro', 'parent_names': [], 'family_names': [],
        'organisation_names': [], 'selected_keys': [f"{PASTE_KEY}_{added.json()['index']}"]})
    assert reply.json()['check_by_eye'] is True
