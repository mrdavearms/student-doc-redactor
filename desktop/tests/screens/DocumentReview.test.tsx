// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, within, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import DocumentReview from '../../src/pages/DocumentReview';
import { useStore } from '../../src/store';
import { api } from '../../src/api';
import type { DocumentPII, PIIMatch, WorkflowMode } from '../../src/types';
import { axeViolations } from '../helpers/a11y';
import { doc, match, selectedKeys } from '../helpers/review';

const state = () => useStore.getState();

function open(documents: DocumentPII[], mode: WorkflowMode = 'redact') {
  state().setWorkflowMode(mode);
  state().setDetectionResults({ documents, total_matches: 0, failed_documents: [] });
  state().setDetectionParamsKey('fp');
  state().navigateTo('document_review');
  return render(<DocumentReview />);
}

const report = () => doc('report.pdf', [
  match('Mei Tran'), match('Mei Tran', { page_num: 2, line_num: 7 }),
  match('Young', { common_word: true, category: 'Parent/Guardian' }),
  match('0412 345 678', { category: 'Phone number' }),
  match('Kew Clinic', { category: 'ORGANIZATION (NER)', confidence_label: 'medium' }),
]);

const box = (name: RegExp) => screen.getByRole('checkbox', { name });
const announced = () => screen.getAllByRole('status').map((e) => e.textContent).join(' ');
const summary = () => screen.getByTestId('review-summary').textContent;

beforeEach(() => {
  vi.spyOn(api, 'discardDetection').mockResolvedValue({ discarded: 0 });
  state().reset();
  state().setInputMode('folder');
});
afterEach(() => vi.restoreAllMocks());

/** Stands in for the engine: appends to its own list and returns the position. */
function engine(common: (text: string) => boolean = () => false) {
  const lists: Record<string, number> = {};
  for (const d of state().detectionResults!.documents) lists[d.path] = d.matches.length;
  return vi.spyOn(api, 'addManualPII').mockImplementation(async ({ doc_path, text, page_num }) => ({
    match: match(text, {
      source: 'manual', category: 'Manual', page_num, line_num: 0, context: text, common_word: common(text),
    }) as PIIMatch,
    index: lists[doc_path]++,
  }));
}

describe('DocumentReview: rows', () => {
  it('shows one row per text with its count, pages and plain category', () => {
    open([report()]);
    expect(screen.getAllByRole('checkbox')).toHaveLength(4);
    expect(box(/^Mei Tran on 2 lines, pages 1 and 2$/)).toBeChecked();
    expect(box(/^Mei Tran/)).toHaveAccessibleDescription(/Student name/);
    expect(screen.getByText(/common word, matched only when capitalised/)).toBeInTheDocument();
    expect(summary()).toBe('4 of 4 items will be removed from this document');
    expect(document.body.textContent).not.toMatch(/\bPII\b|\bNER\b/);
  });

  it('ticks and unticks every occurrence from the keyboard', async () => {
    const d = report();
    open([d]);
    box(/^Mei Tran/).focus();
    await userEvent.keyboard(' ');
    expect(box(/^Mei Tran/)).not.toBeChecked();
    expect(selectedKeys([d], state().userSelections)).toEqual([2, 3, 4].map((i) => `/tmp/report.pdf_${i}`));
    expect(summary()).toBe('3 of 4 items will be removed from this document');
    await userEvent.keyboard(' ');
    expect(selectedKeys([d], state().userSelections)).toHaveLength(5);
  });

  it('shows a mixed row as mixed, says it is still removed, and ticks all on a click', async () => {
    open([report()]);
    state().toggleSelection('/tmp/report.pdf_1');
    await waitFor(() => expect(box(/^Mei Tran/)).toBePartiallyChecked());
    expect(screen.getByText(/still be removed everywhere/)).toBeInTheDocument();
    expect(summary()).toMatch(/^4 of 4/);
    await userEvent.click(box(/^Mei Tran/));
    expect(box(/^Mei Tran/)).toBeChecked();
    expect(box(/^Mei Tran/)).not.toBePartiallyChecked();
  });

  it('opens the list of places', async () => {
    open([report()]);
    const button = screen.getByRole('button', { name: 'Show all 2 lines for Mei Tran' });
    expect(button).toHaveAttribute('aria-expanded', 'false');
    await userEvent.click(button);
    expect(button).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByText('Page 2, line 7:')).toBeInTheDocument();
    expect(document.body.textContent).not.toContain('**');
  });

  it('keeps the de-identify defaults and explains them', () => {
    open([report()], 'deidentify');
    expect(box(/^Kew Clinic/)).not.toBeChecked();
    expect(screen.getByText(/left out by default, tick to remove/)).toBeInTheDocument();
    expect(summary()).toBe('3 of 4 items will be replaced with labels in this document');
  });
});

describe('DocumentReview: search, filter and bulk ticks', () => {
  it('filters by text and says how many are shown', async () => {
    open([report()]);
    await userEvent.type(screen.getByRole('searchbox', { name: 'Search these items' }), 'mei');
    await waitFor(() => expect(screen.getAllByRole('checkbox')).toHaveLength(1));
    expect(announced()).toContain('Showing 1 of 4 rows.');
  });

  it('filters by kind with counts, and changes only the rows shown', async () => {
    const d = report();
    open([d]);
    const kinds = screen.getByRole('combobox', { name: 'Kind of item' });
    expect(within(kinds).getAllByRole('option').map((o) => o.textContent)).toEqual([
      'Everything (4)', 'People’s names (2)', 'Phone numbers (1)', 'Organisations and places (1)',
    ]);
    await userEvent.selectOptions(kinds, 'name');
    await userEvent.click(screen.getByRole('button', { name: 'Untick all shown (changes 2 rows)' }));
    expect(selectedKeys([d], state().userSelections)).toEqual(['/tmp/report.pdf_3', '/tmp/report.pdf_4']);
    expect(announced()).toContain('2 rows unticked.');
    await userEvent.click(screen.getByRole('button', { name: 'Untick all shown (no change)' }));
    expect(announced()).toContain('Nothing changed.');
    await userEvent.selectOptions(kinds, 'all');
    await userEvent.click(screen.getByRole('button', { name: 'Tick all shown (changes 2 rows)' }));
    expect(summary()).toMatch(/^4 of 4/);
  });

  it('offers a way back when nothing matches', async () => {
    open([report()]);
    await userEvent.type(screen.getByRole('searchbox'), 'zzz');
    await userEvent.click(await screen.findByRole('button', { name: 'Show everything' }));
    await waitFor(() => expect(screen.getAllByRole('checkbox')).toHaveLength(4));
    expect(screen.getByRole('searchbox')).toHaveFocus();
    expect(announced()).toContain('Showing all 4 rows.');
  });

  it('handles 2,000 different items', async () => {
    const many = Array.from({ length: 2000 }, (_, i) => match(`Person ${i}`, { page_num: i + 1 }));
    const started = performance.now();
    open([doc('long.pdf', many)]);
    expect(document.querySelectorAll('input[type=checkbox]')).toHaveLength(2000);
    await userEvent.click(document.querySelectorAll('input[type=checkbox]')[1500]);
    expect(summary()).toMatch(/^1999 of 2000/);
    expect(performance.now() - started).toBeLessThan(4500);
  });
});

describe('DocumentReview: documents', () => {
  const three = () => [
    report(),
    doc('empty.pdf', []),
    doc('scan.pdf', [], { unread_pages: [2, 3], not_fully_checked: true }),
  ];

  it('lists every document with its status', () => {
    open(three());
    const nav = screen.getByRole('navigation', { name: /^Documents/ });
    const rows = within(nav).getAllByRole('button').map((b) => b.textContent);
    expect(rows).toEqual([
      'report.pdf4 items', 'empty.pdfNothing found',
      'scan.pdfNothing foundPages 2 and 3 could not be read in full',
    ]);
    expect(within(nav).getByRole('button', { name: /report\.pdf/ })).toHaveAttribute('aria-current', 'true');
  });

  it('visits documents with nothing found, moves focus to the heading and marks them reviewed', async () => {
    open(three());
    await userEvent.click(screen.getByRole('button', { name: /Next document/ }));
    const heading = screen.getByRole('heading', { level: 1 });
    expect(heading).toHaveTextContent('empty.pdf, document 2 of 3');
    expect(heading).toHaveFocus();
    expect(screen.getByText('Nothing was found in this document')).toBeInTheDocument();
    expect(screen.getByText(/does not prove/)).toBeInTheDocument();
    expect(state().reviewedDocs).toEqual(['/tmp/report.pdf']);
    await userEvent.click(screen.getByRole('button', { name: /Next document/ }));
    await userEvent.click(screen.getByRole('button', { name: /Continue to summary/ }));
    expect(state().currentScreen).toBe('final_confirmation');
    expect(state().reviewedDocs).toHaveLength(3);
  });

  it('warns about pages that could not be read and never implies clean', async () => {
    open(three());
    await userEvent.click(screen.getByRole('button', { name: /scan\.pdf/ }));
    expect(screen.getByRole('heading', { level: 1 })).toHaveFocus();
    expect(screen.getAllByText('Pages 2 and 3 could not be read in full')).toHaveLength(2);
    expect(screen.getByText('Nothing was found in the parts the app could read')).toBeInTheDocument();
    expect(screen.queryByText(/clean/i)).not.toBeInTheDocument();
  });

  it('says it could not confirm when the engine did not report on pages', () => {
    open([doc('old.pdf', [], { unread_pages: undefined, not_fully_checked: undefined })]);
    expect(screen.getByText('The app could not confirm that every page was read')).toBeInTheDocument();
    expect(screen.queryByText('Nothing was found in this document')).not.toBeInTheDocument();
  });

  it('skips with the ticks kept as they are', async () => {
    open(three());
    await userEvent.click(box(/^Young/));
    const before = { ...state().userSelections };
    await userEvent.click(screen.getByRole('button', { name: 'Skip to summary' }));
    expect(state().currentScreen).toBe('final_confirmation');
    expect(state().userSelections).toEqual(before);
  });

  it('goes through who’s who when de-identifying', async () => {
    open([report()], 'deidentify');
    await userEvent.click(screen.getByRole('button', { name: /Continue to who’s who/ }));
    expect(state().currentScreen).toBe('people_review');
  });

  it('copes with no documents', () => {
    open([]);
    expect(screen.getByText('There are no documents to review.')).toBeInTheDocument();
  });
});

describe('DocumentReview: adding by hand', () => {
  const field = () => screen.getByRole('textbox', { name: 'Text to remove' });

  it('accepts two characters and submits on Enter', async () => {
    open([report()]);
    const add = engine();
    await userEvent.type(field(), 'Vo{Enter}');
    expect(add).toHaveBeenCalledWith({ doc_path: '/tmp/report.pdf', text: 'Vo', page_num: 1 });
    expect(await screen.findByRole('checkbox', { name: /^Vo everywhere it appears$/ })).toBeChecked();
    expect(screen.getAllByText(/removed everywhere it appears in this document/).length).toBeGreaterThan(0);
    expect(field()).toHaveValue('');
    expect(field()).toHaveFocus();
    expect(state().userSelections['/tmp/report.pdf_5']).toBe(true);
  });

  it('refuses one character and a bad page', async () => {
    open([report()]);
    const add = engine();
    await userEvent.type(field(), 'V{Enter}');
    expect(field()).toHaveAccessibleDescription(/at least 2 characters/);
    await userEvent.type(field(), 'o');
    await userEvent.clear(screen.getByRole('textbox', { name: 'Page you saw it on' }));
    await userEvent.type(field(), '{Enter}');
    expect(screen.getByText('Enter a page number, 1 or higher.')).toBeInTheDocument();
    expect(add).not.toHaveBeenCalled();
  });

  it('ticks an item that is already listed instead of adding it twice', async () => {
    open([report()]);
    const add = engine();
    await userEvent.click(box(/^Mei Tran/));
    await userEvent.type(field(), 'mei tran{Enter}');
    expect((await screen.findAllByText(/Already in the list, found on 2 lines/)).length).toBeGreaterThan(0);
    expect(box(/^Mei Tran/)).toBeChecked();
    expect(add).not.toHaveBeenCalled();
  });

  it('adds a lowercase common word as its own row without the capitals badge (rule 7a)', async () => {
    open([report()]);
    const add = engine((t) => t !== t.toLowerCase());
    await userEvent.type(field(), 'young{Enter}');
    const row = await screen.findByRole('checkbox', { name: /^young everywhere/ });
    expect(add).toHaveBeenCalledOnce();
    expect(row).not.toHaveAccessibleDescription(/capitalised|capital letter/);
    expect(box(/^Young on 1 line, page 1$/)).toHaveAccessibleDescription(/capitalised/);
  });

  it('adds to every document and names each one', async () => {
    open([report(), doc('b.pdf', []), doc('c.pdf', [match('Vo')])]);
    const add = engine();
    await userEvent.click(screen.getByRole('checkbox', { name: 'Also look in the other 2 documents' }));
    const page = screen.getByRole('textbox', { name: 'Page you saw it on' });
    await userEvent.clear(page);
    await userEvent.type(page, '4');
    await userEvent.type(field(), 'Vo{Enter}');
    const done = await screen.findByRole('group', { name: 'What was added' });
    expect(add.mock.calls.map(([c]) => [c.doc_path, c.page_num])).toEqual([['/tmp/report.pdf', 4], ['/tmp/b.pdf', 1]]);
    // Only the document it was typed in for is one somebody says it is in.
    expect(add.mock.calls.map(([c]) => c.added_everywhere ?? false)).toEqual([false, true]);
    expect(done).toHaveTextContent('b.pdf: Added.');
    expect(done).toHaveTextContent('c.pdf: Already in the list, found on 1 line.');
  });

  it('tells the engine when an item added everywhere is typed for this document', async () => {
    const everywhere = { source: 'manual', category: 'Manual', line_num: 0, added_everywhere: true };
    open([doc('b.pdf', [match('Ana'), match('Vo', everywhere)])]);
    const add = vi.spyOn(api, 'addManualPII').mockResolvedValue({
      match: match('Vo', { ...everywhere, added_everywhere: false }), index: 1 });
    await userEvent.type(field(), 'Vo{Enter}');
    expect((await screen.findAllByText(/It is ticked, so it will be removed/)).length).toBeGreaterThan(0);
    expect(add).toHaveBeenCalledWith({ doc_path: '/tmp/b.pdf', text: 'Vo', page_num: 1 });
    const matches = state().detectionResults!.documents[0].matches;
    expect(matches.map((m) => [m.text, m.added_everywhere ?? false])).toEqual([['Ana', false], ['Vo', false]]);
    // Said once is enough.
    await userEvent.type(field(), 'Vo{Enter}');
    expect(add).toHaveBeenCalledTimes(1);
  });

  it('reports a failure per document, keeps the text, and can be retried', async () => {
    open([report(), doc('b.pdf', [])]);
    const add = engine();
    const works = add.getMockImplementation()!;
    add.mockImplementation(async (p) => {
      if (p.doc_path === '/tmp/b.pdf') throw new Error('Cannot open PDF: broken');
      return works(p);
    });
    await userEvent.click(screen.getByRole('checkbox', { name: 'Also look in the other document' }));
    await userEvent.type(field(), 'Vo{Enter}');
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('“Vo” was not added to 1 of 2 documents');
    expect(alert).toHaveTextContent(/b\.pdf: One of the PDFs couldn't be read/);
    expect(field()).toHaveValue('Vo');
    add.mockImplementation(works);
    await userEvent.type(field(), '{Enter}');
    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());
    expect(state().detectionResults!.documents.map((d) => d.matches.length)).toEqual([6, 1]);
  });

  it('refuses to show an item as ticked when the engine’s list has moved on (rules 31, 41)', async () => {
    open([report()]);
    vi.spyOn(api, 'addManualPII').mockResolvedValue({ match: match('Vo', { source: 'manual' }), index: 6 });
    await userEvent.type(field(), 'Vo{Enter}');
    expect(await screen.findByRole('alert')).toHaveTextContent(/detection step needs to run again/);
    expect(state().detectionResults!.documents[0].matches).toHaveLength(5);
    expect(state().detectionParamsKey).toBe('');
  });

  it('counts places in pasted text, and says when there are none', async () => {
    open([doc('paste', [match('Mei Tran')])]);
    state().setInputMode('paste');
    state().setPastedText('Vo and Vo met Mei Tran.');
    await waitFor(() => expect(screen.queryByRole('textbox', { name: 'Page you saw it on' })).not.toBeInTheDocument());
    engine();
    await userEvent.type(field(), 'Vo{Enter}');
    expect((await screen.findAllByText(/Found in 2 places in your text/)).length).toBeGreaterThan(0);
    await userEvent.type(field(), 'Kim{Enter}');
    expect((await screen.findAllByText(/not found in your text/)).length).toBeGreaterThan(0);
  });
});

describe('DocumentReview: accessibility', () => {
  it.each<[string, () => DocumentPII[]]>([
    ['items', () => [report()]],
    ['several documents', () => [report(), doc('b.pdf', [])]],
    ['nothing found', () => [doc('b.pdf', [])]],
    ['unread pages', () => [doc('c.pdf', [match('Mei')], { unread_pages: [1], not_fully_checked: true })]],
    ['no documents', () => []],
  ])('has no violations with %s', async (_name, docs) => {
    const { container } = open(docs());
    expect(await axeViolations(container)).toEqual([]);
  });

  it('has none after opening places, filtering to nothing and a failed add', async () => {
    const { container } = open([report(), doc('b.pdf', [])]);
    await userEvent.click(screen.getByRole('button', { name: /Show all 2 lines/ }));
    expect(await axeViolations(container)).toEqual([]);
    vi.spyOn(api, 'addManualPII').mockRejectedValue(new Error('x'));
    await userEvent.type(screen.getByRole('textbox', { name: 'Text to remove' }), 'Vo{Enter}');
    await screen.findByRole('alert');
    await userEvent.type(screen.getByRole('searchbox'), 'zzz');
    await screen.findByText(/No items match/);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('can be worked by Tab alone, in reading order', async () => {
    open([report(), doc('b.pdf', [])]);
    const seen: string[] = [];
    for (let i = 0; i < 9; i++) {
      await userEvent.tab();
      const el = document.activeElement as HTMLElement;
      seen.push(el.getAttribute('type') === 'checkbox' ? 'checkbox' : el.tagName.toLowerCase());
    }
    expect(seen).toEqual(['button', 'button', 'button', 'input', 'select', 'button', 'button', 'checkbox', 'button']);
  });
});
