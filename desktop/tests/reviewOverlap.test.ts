/**
 * Which rows are one text to the engine, and which unticked rows it still
 * removes. The engine's rule is `_pii_visible_in_text` (src/core/redactor.py)
 * with `case_rules.py`: words split on whitespace and hyphens, apostrophes
 * folded, two characters or fewer exact, a common word not in all lowercase.
 */
import { describe, it, expect } from 'vitest';
import {
  countInText, findCoveringGroup, groupMatches, removedItems, stillRemoved,
} from '../src/lib/reviewGroups';
import { match } from './helpers/review';
import type { PIIMatch } from '../src/types';

const common = (t: string) => match(t, { common_word: true });
const byHand = (t: string) => match(t, { source: 'manual', category: 'Manual' });
const m = (x: string | PIIMatch) => (typeof x === 'string' ? match(x) : x);

describe('what is one row', () => {
  it.each<[string | PIIMatch, string | PIIMatch, boolean, string]>([
    ['Mei Li', 'Mei  Li', true, 'two spaces'],
    ['Mei Li', 'Mei\u00a0Li', true, 'a non-breaking space'],
    ['Mei Li', 'Mei\nLi', true, 'a line break'],
    ['Smith-Jones', 'Smith Jones', true, 'hyphen or space'],
    ['Smith-Jones', 'Smith - Jones', true, 'hyphen with spaces'],
    ['Smith-Jones', 'Smith\u2013Jones', true, 'en dash'],
    ["O'Brien", 'O\u2019Brien', true, 'straight or curly apostrophe'],
    ['Priya', 'PRIYA', true, 'capitals, ordinary name'],
    [common('Young'), common('YOUNG'), true, 'capitals, common word'],
    ['Li', 'LI', false, 'two letters: exact case (rule 7)'],
    ['Li', 'li', false, 'two letters: exact case (rule 7)'],
    [common('Young'), byHand('young'), false, 'common word typed in lowercase (rule 7a)'],
    ['Smith-Jones', 'SmithJones', false, 'run together: "SmithJones" does not find "Smith Jones"'],
    ["O'Brien", 'OBrien', false, 'no apostrophe'],
    ["O'Brien", 'O`Brien', false, 'a backtick is not an apostrophe to the engine'],
    ['Mei Li', 'Li Mei', false, 'word order'],
    ['Mei Li', 'Mei', false, 'a shorter name'],
    ['Anna-Li', 'Anna_Li', false, 'an underscore is not a separator'],
    ['José', 'Jose', false, 'an accent'],
  ])('%j and %j: %s (%s)', (a, b, together) => {
    expect(groupMatches([m(a), m(b)])).toHaveLength(together ? 1 : 2);
  });

  it('shows a different spelling, but not one that only differs by spaces', () => {
    const [g] = groupMatches([match('Smith-Jones'), match('Smith  Jones'), match('Smith Jones')]);
    expect(g.text).toBe('Smith-Jones');
    expect(g.alsoWritten).toEqual(['Smith Jones']);
  });

  it('does not let a hyphenated row stand in for a typed spelling with a space', () => {
    // The PDF search is literal about hyphens, so the typed text must be sent too.
    const groups = groupMatches([match('Smith-Jones'), match('Mei Li')]);
    expect(findCoveringGroup(groups, 'Smith Jones')).toBeNull();
    expect(findCoveringGroup(groups, 'smith-jones')?.text).toBe('Smith-Jones');
    expect(findCoveringGroup(groups, 'mei  li')?.text).toBe('Mei Li');
  });

  it('counts places in pasted text across spaces and hyphens', () => {
    expect(countInText('Smith-Jones, Smith  Jones and Smith Jones', 'Smith Jones', false)).toBe(3);
  });
});

describe('unticked rows the engine still removes', () => {
  /** `ticked` and `unticked` are the rows' texts. */
  const check = (unticked: (string | PIIMatch)[], ticked: (string | PIIMatch)[]) => {
    const matches = [...unticked, ...ticked].map(m);
    const selections = Object.fromEntries(matches.map((_, i) => [`/d_${i}`, i >= unticked.length]));
    const groups = groupMatches(matches);
    const still = stillRemoved(groups, '/d', selections);
    return groups.filter((g) => still.has(g.key)).map((g) => {
      const s = still.get(g.key)!;
      return [g.text, s.whole ? 'whole' : 'part', ...s.by.map((b) => b.text)];
    });
  };

  it.each<[string, (string | PIIMatch)[], (string | PIIMatch)[], unknown[]]>([
    ['every word ticked', ['Mei Li'], ['Mei', 'Li'], [['Mei Li', 'whole', 'Mei', 'Li']]],
    ['one word ticked', ['Mei Li'], ['Li'], [['Mei Li', 'part', 'Li']]],
    ['two letters in another case', ['MEI LI'], ['Li'], []],
    ['ordinary name in another case', ['MEI LI'], ['Mei'], [['MEI LI', 'part', 'Mei']]],
    ['a common word in lowercase', ['young carers'], [common('Young')], []],
    ['a common word with a capital', ['Will Young'], [common('Young')], [['Will Young', 'part', 'Young']]],
    ['typed in lowercase covers the capitals', [common('Young')], [byHand('young')], [['Young', 'whole', 'young']]],
    ['part of a word only', ['Annual Fund'], ['Ann'], []],
    ['half of a hyphenated name', ['Smith-Jones'], ['Jones'], [['Smith-Jones', 'part', 'Jones']]],
    ['a possessive', ['Mei’s'], ['Mei'], [['Mei’s', 'whole', 'Mei']]],
    ['a longer row does not cover a shorter one', ['Mei'], ['Mei Li'], []],
    ['nothing in common', ['Kim Vo'], ['Mei'], []],
  ])('%s', (_what, unticked, ticked, expected) => {
    expect(check(unticked, ticked)).toEqual(expected);
  });

  it('is only partly covered when one written form escapes', () => {
    // "Li" does not match "LI", so "MEI LI" keeps its surname.
    expect(check(['Mei Li', 'MEI LI'], ['Mei', 'Li'])).toEqual([['Mei Li', 'part', 'Mei', 'Li']]);
  });

  it('counts what will really go, once per item', () => {
    const matches = ['Mei Li', 'Mei', 'Li', 'Li', 'Li Vo'].map(m);
    const selections = { '/d_0': false, '/d_1': true, '/d_2': true, '/d_3': true, '/d_4': false };
    const r = removedItems(groupMatches(matches), '/d', selections);
    expect(r.items.map((g) => g.text)).toEqual(['Mei Li', 'Mei', 'Li']);
    expect([r.notTicked, r.partly]).toEqual([1, 1]);
  });

  it('stays quick with thousands of rows', () => {
    const matches = Array.from({ length: 3000 }, (_, i) => match(`Person ${i} Surname${i}`));
    const groups = groupMatches(matches);
    const half = Object.fromEntries(matches.map((_, i) => [`/d_${i}`, i % 2 === 0]));
    const started = performance.now();
    expect(stillRemoved(groups, '/d', half).size).toBe(0);
    expect(performance.now() - started).toBeLessThan(1500);
  });
});
