import { describe, it, expect, beforeEach } from 'vitest';
import {
  numberCore,
  countInText, filterGroups, findCoveringGroup, groupMatches, groupSelectionKeys, groupState,
  kindCounts, kindOf, leftOutByDefault, pagesPhrase, plainCategory,
} from '../src/lib/reviewGroups';
import { checkBadge, checkState } from '../src/lib/reviewStatus';
import { roleRefusal } from '../src/lib/reviewPeople';
import { useStore } from '../src/store';
import { doc, match, selectedKeys } from './helpers/review';

const texts = (ms: ReturnType<typeof match>[]) => groupMatches(ms).map((g) => g.text);

describe('groupMatches', () => {
  it('makes one row of a text found many times, with its places in order', () => {
    const [g, ...rest] = groupMatches([
      match('Mei Tran', { page_num: 3, line_num: 2 }),
      match('Mei Tran', { page_num: 1, line_num: 9 }),
      match('Mei Tran', { page_num: 1, line_num: 4 }),
    ]);
    expect(rest).toEqual([]);
    expect(g.indices).toEqual([0, 1, 2]);
    expect(g.pages).toEqual([1, 3]);
    expect(g.places.map((p) => [p.page, p.line])).toEqual([[1, 4], [1, 9], [3, 2]]);
  });

  it('ignores case for ordinary names and says how else it is written', () => {
    const [g, ...rest] = groupMatches([match('Priya'), match('PRIYA')]);
    expect(rest).toEqual([]);
    expect(g.alsoWritten).toEqual(['PRIYA']);
  });

  it('keeps two-letter names apart by case (rule 7)', () => {
    expect(texts([match('Li'), match('LI'), match('Li')])).toEqual(['Li', 'LI']);
  });

  it('joins the capitalised forms of a common word but not a hand-typed lowercase one (rule 7a)', () => {
    const groups = groupMatches([
      match('Young', { common_word: true }),
      match('YOUNG', { common_word: true }),
      match('young', { source: 'manual', category: 'Manual', common_word: false }),
    ]);
    expect(groups.map((g) => [g.text, g.commonWord, g.indices])).toEqual([
      ['young', false, [2]],
      ['Young', true, [0, 1]],
    ]);
  });

  it('treats straight and curly apostrophes as one text, and different texts as different', () => {
    expect(texts([match("O'Brien"), match('O’Brien'), match('Brien'), match('Smith Jones'), match('SmithJones')]))
      .toEqual(["O'Brien", 'Brien', 'Smith Jones', 'SmithJones']);
  });

  it('puts every match in exactly one group', () => {
    const ms = ['Li', 'li', 'LI', 'Mei', 'mei', 'Young', 'O’Brien', "O'brien"].map((t) => match(t));
    const all = groupMatches(ms).flatMap((g) => g.indices).sort((a, b) => a - b);
    expect(all).toEqual(ms.map((_, i) => i));
  });

  it('shows an item added by hand first, with no place of its own', () => {
    const [g] = groupMatches([match('Mei'), match('Kim', { source: 'manual', category: 'Manual' })]);
    expect(g.text).toBe('Kim');
    expect(g.pages).toEqual([]);
    expect(g.categories).toEqual(['Added by you']);
  });

  it('keeps the surest confidence and every distinct category', () => {
    const [g] = groupMatches([
      match('Mei', { confidence_label: 'low', category: 'Person name (NER)' }),
      match('Mei', { confidence_label: 'high' }),
    ]);
    expect(g.confidence).toBe('high');
    expect(g.categories).toEqual(['Name (found automatically)', 'Student name']);
  });
});

describe('a number in any spacing', () => {
  it('is one row and is counted, but only its own spellings are covered', () => {
    const forms = ['123456789', '123 456 789', '123-456-789'];
    const groups = groupMatches(forms.map((text) => match(text)));
    expect(groups).toHaveLength(1);
    expect(groups[0].alsoWritten).toEqual(forms.slice(1));
    expect(findCoveringGroup(groups, '123-456-789')).toBe(groups[0]);
    // The engine gets each new spelling; it shows in the same row.
    expect(findCoveringGroup(groups, '1234 56789')).toBeNull();
    expect(countInText('123-456-789, 123 456789-1, VSN123456789Jane and 1234567890', '123456789', false)).toBe(3);
  });

  it('is not a date, a name or a short number', () => {
    expect(['12/03/2015', '12-03-2015', 'Mei Li', '3101', 'Year 2015'].map(numberCore)).toEqual(Array(5).fill(null));
  });
});

describe('groupState', () => {
  const [g] = groupMatches([match('Mei'), match('Mei')]);
  it('is all, none or mixed', () => {
    expect(groupState(g, '/d', { '/d_0': true, '/d_1': true })).toBe('all');
    expect(groupState(g, '/d', { '/d_0': false, '/d_1': false })).toBe('none');
    expect(groupState(g, '/d', { '/d_0': true, '/d_1': false })).toBe('mixed');
  });
  it('reads a missing answer as unticked, because that is how it is sent', () => {
    expect(groupState(g, '/d', {})).toBe('none');
  });
});

describe('the submitted selection is unchanged by grouping', () => {
  const documents = [
    doc('a.pdf', [match('Mei'), match('Li'), match('Mei', { page_num: 2 }), match('Young', { common_word: true })]),
    doc('b.pdf', [match('Mei'), match('0412 345 678', { category: 'Phone number' })]),
  ];
  const start = () => {
    useStore.getState().setWorkflowMode('redact');
    useStore.getState().setDetectionResults({ documents, total_matches: 6, failed_documents: [] });
  };
  const sent = () => selectedKeys(documents, useStore.getState().userSelections);
  beforeEach(start);

  it('is the same with nothing changed', () => {
    expect(sent()).toEqual(['/tmp/a.pdf_0', '/tmp/a.pdf_1', '/tmp/a.pdf_2', '/tmp/a.pdf_3', '/tmp/b.pdf_0', '/tmp/b.pdf_1']);
  });

  it('matches ticking each occurrence by hand, for every row and both ways', () => {
    for (const d of documents) {
      for (const g of groupMatches(d.matches)) {
        start();
        g.indices.forEach((i) => useStore.getState().toggleSelection(`${d.path}_${i}`));
        const oldWay = { ...useStore.getState().userSelections };
        const oldSent = sent();
        start();
        useStore.getState().setSelections(groupSelectionKeys([g], d.path), false);
        expect(useStore.getState().userSelections).toEqual(oldWay);
        // Order too: the paste pathway sends the keys in insertion order.
        expect(Object.keys(useStore.getState().userSelections)).toEqual(Object.keys(oldWay));
        expect(sent()).toEqual(oldSent);
        useStore.getState().setSelections(groupSelectionKeys([g], d.path), true);
        expect(sent()).toHaveLength(6);
      }
    }
  });

  it('leaves a mixed row exactly as it was until it is clicked', () => {
    useStore.getState().toggleSelection('/tmp/a.pdf_2');
    const [mei] = groupMatches(documents[0].matches);
    expect(groupState(mei, '/tmp/a.pdf', useStore.getState().userSelections)).toBe('mixed');
    expect(sent()).not.toContain('/tmp/a.pdf_2');
    expect(sent()).toContain('/tmp/a.pdf_0');
  });

  it('changing ticks clears the who’s-who answers (rule 54)', () => {
    useStore.setState({ personRoles: { 'Kim Vo': 'teacher' }, peopleAutoSkippedKey: 'x' });
    useStore.getState().setSelections(['/tmp/a.pdf_0'], false);
    expect(useStore.getState().personRoles).toEqual({});
    expect(useStore.getState().peopleAutoSkippedKey).toBe('');
  });
});

describe('reviewed documents', () => {
  it('are remembered once and forgotten by a new scan or a change of pathway', () => {
    const results = { documents: [doc('a.pdf', [match('Mei')])], total_matches: 1, failed_documents: [] };
    const s = () => useStore.getState();
    s().setWorkflowMode('redact');
    s().setDetectionResults(results);
    s().markDocReviewed('/tmp/a.pdf');
    s().markDocReviewed('/tmp/a.pdf');
    expect(s().reviewedDocs).toEqual(['/tmp/a.pdf']);
    s().setWorkflowMode('deidentify');
    expect(s().reviewedDocs).toEqual([]);
    s().markDocReviewed('/tmp/a.pdf');
    s().setDetectionResults(results);
    expect(s().reviewedDocs).toEqual([]);
  });
});

describe('kinds and filters', () => {
  it.each([
    ['Student name (nickname)', 'name'], ['Parent/Guardian', 'name'], ['Family member (user-provided)', 'name'],
    ['Person name (NER variation)', 'name'], ['Phone number', 'phone'], ['Email address', 'email'],
    ['Address', 'address'], ['Date of birth', 'date'], ['Date/Time (NER)', 'date'], ['Medicare number', 'id'],
    ['Centrelink CRN', 'id'], ['Student ID', 'id'], ['NDIS number', 'id'], ['ABN', 'id'], ['Passport number', 'id'],
    ['Organisation name', 'place'], ['ORGANIZATION (NER)', 'place'], ['Location (NER)', 'place'],
    ['NRP (NER)', 'other'], ['Manual', 'manual'],
  ])('%s is %s', (category, kind) => expect(kindOf(category)).toBe(kind));

  it('never shows engine jargon', () => {
    for (const c of ['Manual', 'NRP (NER)', 'URL (NER)', 'Parent/Guardian (user-provided)', 'Person name (NER)']) {
      expect(plainCategory(c)).not.toMatch(/NER|user-provided|Manual/);
    }
  });

  it('filters by text and kind, and counts rows not matches', () => {
    const groups = groupMatches([
      match('Mei'), match('Mei'), match('O’Brien'), match('0412 345 678', { category: 'Phone number' }),
    ]);
    expect(kindCounts(groups)).toEqual([{ kind: 'name', count: 2 }, { kind: 'phone', count: 1 }]);
    expect(filterGroups(groups, "o'b", 'all').map((g) => g.text)).toEqual(['O’Brien']);
    expect(filterGroups(groups, '', 'phone').map((g) => g.text)).toEqual(['0412 345 678']);
    expect(filterGroups(groups, 'mei', 'phone')).toEqual([]);
  });

  it('marks only de-identify guesses as left out by default', () => {
    const ms = [match('Working Memory', { category: 'ORGANIZATION (NER)' })];
    const [g] = groupMatches(ms);
    expect(leftOutByDefault(g, ms, 'deidentify')).toBe(true);
    expect(leftOutByDefault(g, ms, 'redact')).toBe(false);
  });
});

describe('pagesPhrase', () => {
  it.each([
    [[3], 'page 3'], [[2, 1], 'pages 1 and 2'], [[1, 2, 3, 4], 'pages 1 to 4'],
    [[1, 2, 4], 'pages 1, 2 and 4'], [[1, 2, 3, 7], 'pages 1 to 3 and 7'], [[5, 5], 'page 5'], [[], ''],
  ])('%j reads as "%s"', (pages, words) => expect(pagesPhrase(pages)).toBe(words));
});

describe('findCoveringGroup', () => {
  const groups = groupMatches([match('Young', { common_word: true }), match('Li'), match('Priya')]);
  it('finds a row that already does the job', () => {
    expect(findCoveringGroup(groups, 'priya')?.text).toBe('Priya');
    expect(findCoveringGroup(groups, 'YOUNG')?.text).toBe('Young');
    expect(findCoveringGroup(groups, ' Li ')?.text).toBe('Li');
  });
  it('does not when the engine would act differently', () => {
    expect(findCoveringGroup(groups, 'young')).toBeNull();
    expect(findCoveringGroup(groups, 'LI')).toBeNull();
    expect(findCoveringGroup(groups, 'Pri')).toBeNull();
  });
});

describe('countInText', () => {
  it('counts whole words under the same case rules as the engine', () => {
    expect(countInText('Li met Mr Li. li, Lina', 'Li', false)).toBe(2);
    expect(countInText('Grace shows grace. GRACE', 'Grace', true)).toBe(2);
    expect(countInText('grace shows Grace', 'grace', false)).toBe(2);
    expect(countInText('O’Brien', "O'Brien", false)).toBe(1);
    expect(countInText('Annual', 'Ann', false)).toBe(0);
    expect(countInText('a (b) c', '(b)', false)).toBe(1);
  });
});

describe('checkState', () => {
  const base = doc('a.pdf', []);
  it('is complete only when the engine says every page was read', () => {
    expect(checkState(base)).toBe('complete');
    expect(checkState({ ...base, unread_pages: [2] })).toBe('unread');
    expect(checkState({ ...base, not_fully_checked: true })).toBe('unread');
    expect(checkState({ ...base, unread_pages: undefined })).toBe('unconfirmed');
    expect(checkState({ ...base, not_fully_checked: undefined })).toBe('unconfirmed');
    expect(checkState({})).toBe('unconfirmed');
  });
  it('words the badge', () => {
    expect(checkBadge(base)).toBeNull();
    expect(checkBadge({ ...base, unread_pages: [2, 3] })).toBe('Pages 2 and 3 could not be read in full');
  });
});

describe('roleRefusal', () => {
  it('accepts the label it asked for, numbered or not', () => {
    expect(roleRefusal('speech  pathologist', '[Speech pathologist]')).toBeNull();
    expect(roleRefusal('Speech pathologist', '[Speech pathologist 2]')).toBeNull();
    expect(roleRefusal('', '[Other person]')).toBeNull();
    expect(roleRefusal('Tutor', undefined)).toBeNull();
  });
  it('says why when the engine refused it', () => {
    expect(roleRefusal('Mei’s mum', '[Other person]')).toMatch(/contains someone’s name/);
    expect(roleRefusal('Teacher 4B', '[Other person 1]')).toMatch(/letters, spaces/);
  });
});
