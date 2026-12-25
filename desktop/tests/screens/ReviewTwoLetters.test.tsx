// @vitest-environment jsdom
/** Two-letter names match exactly as written (rule 7): "li" leaves "Li". */
import { it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import DocumentReview from '../../src/pages/DocumentReview';
import { api } from '../../src/api';
import { exactCaseNote } from '../../src/lib/reviewGroups';
import { useStore } from '../../src/store';
import { doc, match } from '../helpers/review';

const state = () => useStore.getState();
beforeEach(() => {
  vi.spyOn(api, 'discardDetection').mockResolvedValue({ discarded: 0 });
  state().reset();
});
afterEach(() => vi.restoreAllMocks());

it.each([
  ['li', 'Two-letter names are matched exactly as typed: “li” will not remove “Li”.'],
  ['Li', 'Two-letter names are matched exactly as typed: “Li” will not remove “LI”.'],
  ['LI', 'Two-letter names are matched exactly as typed: “LI” will not remove “Li”.'],
  [' li ', 'Two-letter names are matched exactly as typed: “li” will not remove “Li”.'],
  ['42', null], ['l', null], ['', null], ['Lin', null],
  // Rule 7a: a common word typed by hand in lowercase is matched in any case.
  ['grace', null],
])('note for %j', (typed, note) => expect(exactCaseNote(typed)).toBe(note));

it('says so while typing, in the answer, and on the row', async () => {
  state().setDetectionResults({ documents: [doc('a.pdf', [match('Mei Tran'), match('Vo')])], total_matches: 0, failed_documents: [] });
  render(<DocumentReview />);
  vi.spyOn(api, 'addManualPII').mockResolvedValue({ match: match('li', { source: 'manual', category: 'Manual' }), index: 2 });
  const field = screen.getByRole('textbox', { name: 'Text to remove' });
  await userEvent.type(field, 'li');
  expect(field).toHaveAccessibleDescription(/“li” will not remove “Li”/);
  await userEvent.type(field, 'n');
  expect(field).not.toHaveAccessibleDescription(/will not remove/);
  await userEvent.type(field, '{Backspace}{Enter}');
  const added = await screen.findByRole('group', { name: 'What was added' });
  expect(added).toHaveTextContent(/“li” will not remove “Li”/);
  await waitFor(() => expect(screen.getByRole('checkbox', { name: /^li/ }))
    .toHaveAccessibleDescription(/Matched exactly as typed: “li” will not remove “Li”/));
  expect(screen.getByRole('checkbox', { name: /^Vo/ })).toHaveAccessibleDescription(/two letters, matched exactly as written/);
  expect(screen.getByRole('checkbox', { name: /^Mei Tran/ })).not.toHaveAccessibleDescription(/exactly/);
});
