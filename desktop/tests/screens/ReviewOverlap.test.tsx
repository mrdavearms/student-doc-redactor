// @vitest-environment jsdom
/** An unticked row that is still removed must say so, and offer the way out. */
import { it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import DocumentReview from '../../src/pages/DocumentReview';
import FinalConfirmation from '../../src/pages/FinalConfirmation';
import { api } from '../../src/api';
import { useStore } from '../../src/store';
import { axeViolations } from '../helpers/a11y';
import { doc, match, selectedKeys } from '../helpers/review';
import type { WorkflowMode } from '../../src/types';

const state = () => useStore.getState();
const box = (name: RegExp) => screen.getByRole('checkbox', { name });
const summary = () => screen.getByTestId('review-summary').textContent;
const announced = () => screen.getAllByRole('status').map((e) => e.textContent).join(' ');
/** Detection reports a text once per line, however often it is on that line. */
it('counts lines, never places, and one line once', async () => {
  const twice = 'Mei Li sat with Mei  Li';
  open('redact', [doc('c.pdf', [
    match('Mei Li', { page_num: 2, context: twice }), match('Mei  Li', { page_num: 2, context: twice }),
    match('Kim Vo'), match('Kim Vo', { line_num: 9 }),
  ])]);
  expect(box(/^Mei Li on 1 line, page 2$/)).toBeChecked();
  expect(box(/^Kim Vo on 2 lines, page 1$/)).toBeChecked();
  expect(screen.getAllByRole('button', { name: /^Show all/ })).toHaveLength(1);
  await userEvent.type(screen.getByRole('textbox', { name: 'Text to remove' }), 'kim vo{Enter}');
  expect((await screen.findAllByText(/Already in the list, found on 2 lines\./)).length).toBeGreaterThan(0);
  expect(document.body.textContent).not.toMatch(/\d places?\b/);
});

const d = doc('a.pdf', [match('Mei Li'), match('Mei'), match('Li'), match('Mei  Li', { line_num: 4 })]);

function open(mode: WorkflowMode = 'redact', documents = [d]) {
  state().setWorkflowMode(mode);
  state().setDetectionResults({ documents, total_matches: 0, failed_documents: [] });
  return render(<DocumentReview />);
}
beforeEach(() => {
  vi.spyOn(api, 'discardDetection').mockResolvedValue({ discarded: 0 });
  state().reset();
});
afterEach(() => vi.restoreAllMocks());

it('says an unticked name is still removed, counts it, and unticks the others on request', async () => {
  const { container } = open();
  expect(screen.getAllByRole('checkbox', { name: /^Mei\s+Li/ })).toHaveLength(1);
  await userEvent.click(box(/^Mei Li/));
  expect(box(/^Mei Li/)).not.toBeChecked();
  expect(box(/^Mei Li/)).toHaveAccessibleDescription(/Still removed, because “Mei” and “Li” are ticked/);
  expect(announced()).toMatch(/“Mei Li” is still removed, because “Mei” and “Li” are ticked/);
  expect(summary()).toBe('3 of 3 items will be removed from this document, including 1 that is not ticked');
  expect(await axeViolations(container)).toEqual([]);

  await userEvent.click(screen.getByRole('button', { name: /^Untick those too/ }));
  expect(selectedKeys([d], state().userSelections)).toEqual([]);
  expect(screen.queryByText(/Still removed/)).not.toBeInTheDocument();
  expect(box(/^Mei Li/)).toHaveFocus();
  expect(announced()).toMatch(/“Mei” and “Li” unticked/);
  expect(summary()).toBe('0 of 3 items will be removed from this document');
});

it('says when a short ticked row removes part of a longer unticked one', async () => {
  open('deidentify');
  await userEvent.click(box(/^Mei Li/));
  await userEvent.click(box(/^Mei (?!Li)/));
  expect(box(/^Mei Li/)).toHaveAccessibleDescription(/Part of this is still replaced, because “Li” is ticked/);
  expect(summary()).toBe('1 of 3 items will be replaced with labels in this document. Part of 1 other item will be too');
  expect(screen.getByRole('button', { name: /^Untick that too/ })).toBeInTheDocument();
});

it('adding a spelling that joins an unticked row ticks the whole row', async () => {
  open('redact', [doc('b.pdf', [match('Smith-Jones')])]);
  vi.spyOn(api, 'addManualPII').mockResolvedValue({ match: match('Smith Jones', { source: 'manual', category: 'Manual' }), index: 1 });
  await userEvent.click(box(/^Smith-Jones/));
  await userEvent.type(screen.getByRole('textbox', { name: 'Text to remove' }), 'Smith Jones{Enter}');
  await screen.findByRole('group', { name: 'What was added' });
  expect(screen.getAllByRole('checkbox')).toHaveLength(1);
  expect(box(/^Smith-Jones/)).toBeChecked();
});

it('the confirm screen counts items, including one that goes although it is not ticked', () => {
  state().setDetectionResults({ documents: [d], total_matches: 0, failed_documents: [] });
  state().setSelections(['/tmp/a.pdf_0', '/tmp/a.pdf_3'], false);
  render(<FinalConfirmation />);
  const list = screen.getByRole('region', { name: 'What will be blacked out' });
  expect(list).toHaveTextContent('Student name3 items');
  // One number for one thing: the total is the sum of the list under it.
  const total = screen.getByText('Items to black out').nextElementSibling!.textContent;
  const listed = [...list.textContent!.matchAll(/(\d+) items?/g)].reduce((n, m) => n + Number(m[1]), 0);
  expect(Number(total)).toBe(listed);
});
