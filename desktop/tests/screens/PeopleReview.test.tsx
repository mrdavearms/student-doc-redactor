// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import PeopleReview from '../../src/pages/PeopleReview';
import { useStore } from '../../src/store';
import { api } from '../../src/api';
import type { PersonInfo } from '../../src/types';
import { axeViolations } from '../helpers/a11y';
import { doc, match } from '../helpers/review';

const state = () => useStore.getState();
const roles = [
  { key: 'parent', label: 'Parent' }, { key: 'teacher', label: 'Teacher' }, { key: 'other', label: 'Other person' },
];
const person = (full_name: string, over: Partial<PersonInfo> = {}): PersonInfo => ({
  full_name, label: '[Other person]', role: 'other', custom_label: null, suggested_role: 'other',
  confidence: 'unknown', evidence: '', snippet: `Met ${full_name} today`, occurrences: 2, source: 'detected', ...over,
});
const people = () => [
  person('Grace Young', { suggested_role: 'parent', confidence: 'entered', source: 'entered', label: '[Parent]' }),
  person('Kim Vo'),
];

/** Refuses a custom role holding a name, as PseudonymMap does. */
function labelsFrom(body: Record<string, unknown>) {
  const custom = body.person_custom_labels as Record<string, string>;
  const chosen = body.person_roles as Record<string, string>;
  return Object.fromEntries(people().map((p) => {
    const typed = custom[p.full_name];
    if (typed && !/kim|grace/i.test(typed)) return [p.full_name, `[${typed[0].toUpperCase()}${typed.slice(1)}]`];
    if (typed) return [p.full_name, '[Other person]'];
    return [p.full_name, `[${roles.find((r) => r.key === chosen[p.full_name])?.label ?? 'Other person'}]`];
  }));
}

beforeEach(() => {
  vi.spyOn(api, 'discardDetection').mockResolvedValue({ discarded: 0 });
  state().reset();
  state().setWorkflowMode('deidentify');
  state().setDetectionResults({
    documents: [doc('a.pdf', [match('Kim Vo'), match('Kim Vo', { page_num: 2 })])], total_matches: 2, failed_documents: [],
  });
  state().navigateTo('people_review');
  vi.spyOn(api, 'deidentifyPeople').mockImplementation(async () => ({ people: people(), roles }));
  vi.spyOn(api, 'deidentifyLabels').mockImplementation(async (b) => ({ labels: labelsFrom(b) }));
});
afterEach(() => vi.restoreAllMocks());

const role = (name: string) => screen.findByRole('combobox', { name: `Role of ${name}` });

describe('PeopleReview', () => {
  it('lists people with unknowns first and explains the label rule', async () => {
    const { container } = render(<PeopleReview />);
    await role('Kim Vo');
    expect(screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)).toEqual(['Kim Vo', 'Grace Young']);
    expect(screen.getByText(/own labels never contain any part of a name/)).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 1 })).toHaveFocus();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('sends the per-match keys unchanged', async () => {
    render(<PeopleReview />);
    await role('Kim Vo');
    expect(vi.mocked(api.deidentifyPeople).mock.calls[0][0]).toMatchObject({
      selected_keys: ['/tmp/a.pdf_0', '/tmp/a.pdf_1'], documents: ['/tmp/a.pdf'], mode: 'deidentify',
    });
  });

  it('changes a role, keeps focus and order, and commits what is shown', async () => {
    render(<PeopleReview />);
    const kim = await role('Kim Vo');
    kim.focus();
    await userEvent.selectOptions(kim, 'teacher');
    await waitFor(() => expect(screen.getByText('[Teacher]')).toBeInTheDocument());
    expect(kim).toHaveFocus();
    expect(screen.getAllByRole('heading', { level: 2 })[0]).toHaveTextContent('Kim Vo');
    await userEvent.click(screen.getByRole('button', { name: /Continue to summary/ }));
    expect(state().personRoles).toEqual({ 'Kim Vo': 'teacher', 'Grace Young': 'parent' });
    expect(state().currentScreen).toBe('final_confirmation');
  });

  it('uses a role typed in the teacher’s own words', async () => {
    render(<PeopleReview />);
    await userEvent.selectOptions(await role('Kim Vo'), '__custom__');
    await userEvent.type(screen.getByRole('textbox', { name: 'Role in your words for Kim Vo' }), 'Speech pathologist');
    await userEvent.click(screen.getByRole('button', { name: /Continue to summary/ }));
    await waitFor(() => expect(state().currentScreen).toBe('final_confirmation'));
    expect(state().personCustomLabels).toEqual({ 'Kim Vo': 'Speech pathologist' });
  });

  it('shows why a role with a name in it is refused, and does not move on', async () => {
    const { container } = render(<PeopleReview />);
    await userEvent.selectOptions(await role('Kim Vo'), '__custom__');
    const box = screen.getByRole('textbox', { name: 'Role in your words for Kim Vo' });
    await userEvent.type(box, 'Grace’s tutor');
    await userEvent.click(screen.getByRole('button', { name: /Continue to summary/ }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/contains someone’s name/);
    expect(state().currentScreen).toBe('people_review');
    expect(box).toHaveFocus();
    expect(box).toHaveAccessibleDescription(/contains someone’s name/);
    expect(await axeViolations(container)).toEqual([]);
    await userEvent.clear(box);
    await userEvent.type(box, 'Tutor{Enter}');
    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());
    expect(screen.getByText('[Tutor]')).toBeInTheDocument();
  });

  it('checks a role still being typed when Continue is pressed without leaving the box', async () => {
    render(<PeopleReview />);
    await userEvent.selectOptions(await role('Kim Vo'), '__custom__');
    const box = screen.getByRole('textbox', { name: 'Role in your words for Kim Vo' });
    await userEvent.type(box, 'Grace’s tutor');
    // A bare click event, as assistive technology can send: focus never moves.
    fireEvent.click(screen.getByRole('button', { name: /Continue to summary/ }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/contains someone’s name/);
    expect(state().currentScreen).toBe('people_review');
    await userEvent.clear(box);
    await userEvent.type(box, 'Tutor');
    fireEvent.click(screen.getByRole('button', { name: /Continue to summary/ }));
    await waitFor(() => expect(state().currentScreen).toBe('final_confirmation'));
    expect(state().personCustomLabels['Kim Vo']).toBe('Tutor');
  });

  it('stays put when the role could not be checked, and tries again', async () => {
    const { container } = render(<PeopleReview />);
    await userEvent.selectOptions(await role('Kim Vo'), '__custom__');
    vi.mocked(api.deidentifyLabels).mockRejectedValue(new Error('boom'));
    await userEvent.type(screen.getByRole('textbox', { name: 'Role in your words for Kim Vo' }), 'Grace’s tutor');
    await userEvent.click(screen.getByRole('button', { name: /Continue to summary/ }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/The role you typed could not be checked/);
    expect(state().currentScreen).toBe('people_review');
    expect(await axeViolations(container)).toEqual([]);

    expect(screen.getByRole('button', { name: /Continue to summary/ })).toHaveFocus();
    await userEvent.click(screen.getByRole('button', { name: 'Check again' }));
    expect(screen.getByRole('button', { name: 'Check again' })).toHaveFocus();

    // Working again: the refusal is seen, not swallowed.
    vi.mocked(api.deidentifyLabels).mockImplementation(async (b) => ({ labels: labelsFrom(b) }));
    await userEvent.click(screen.getByRole('button', { name: 'Check again' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/contains someone’s name/);
    expect(state().currentScreen).toBe('people_review');
    const box = screen.getByRole('textbox', { name: 'Role in your words for Kim Vo' });
    await userEvent.clear(box);
    await userEvent.type(box, 'Tutor');
    await userEvent.click(screen.getByRole('button', { name: /Continue to summary/ }));
    await waitFor(() => expect(state().currentScreen).toBe('final_confirmation'));
  });

  it('asks for a fresh scan when the engine no longer holds this one (rule 41)', async () => {
    render(<PeopleReview />);
    await userEvent.selectOptions(await role('Kim Vo'), '__custom__');
    state().setDetectionParamsKey('fp');
    vi.mocked(api.deidentifyLabels).mockRejectedValue(new Error('no cached detection data'));
    await userEvent.type(screen.getByRole('textbox', { name: 'Role in your words for Kim Vo' }), 'Tutor');
    await userEvent.click(screen.getByRole('button', { name: /Continue to summary/ }));
    await screen.findByRole('alert');
    expect(state().detectionParamsKey).toBe('');
    expect(state().currentScreen).toBe('people_review');
  });

  it('promises only what the app can check about labels', async () => {
    render(<PeopleReview />);
    await role('Kim Vo');
    const note = screen.getByRole('note');
    expect(note).not.toHaveTextContent(/A label never contains/);
    expect(note).toHaveTextContent(/The app’s own labels never contain any part of a name/);
    expect(note).toHaveTextContent(/cannot recognise every name.*never type a name or initials/);
  });

  it('can ignore someone and change back', async () => {
    render(<PeopleReview />);
    const kim = await role('Kim Vo');
    await userEvent.selectOptions(kim, '__ignore__');
    expect(state().ignoredPeople).toEqual(['Kim Vo']);
    expect(screen.getByText('Not treated as a person’s name.')).toBeInTheDocument();
    await userEvent.selectOptions(kim, '__custom__');
    expect(state().ignoredPeople).toEqual([]);
    expect(screen.getByRole('textbox')).toBeInTheDocument();
  });

  it('shows a load failure and tries again instead of skipping on', async () => {
    vi.mocked(api.deidentifyPeople).mockRejectedValueOnce(new Error('Reading people failed: x'));
    const { container } = render(<PeopleReview />);
    expect(await screen.findByRole('alert')).toHaveTextContent(/could not be loaded/);
    expect(state().currentScreen).toBe('people_review');
    expect(await axeViolations(container)).toEqual([]);
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    await role('Kim Vo');
  });

  it('skips on once when there is nobody, and stays put on the way back', async () => {
    vi.mocked(api.deidentifyPeople).mockResolvedValue({ people: [], roles });
    const first = render(<PeopleReview />);
    await waitFor(() => expect(state().currentScreen).toBe('final_confirmation'));
    first.unmount();
    state().navigateTo('people_review');
    const { container } = render(<PeopleReview />);
    await screen.findByText(/there are no people to describe/);
    expect(state().currentScreen).toBe('people_review');
    expect(await axeViolations(container)).toEqual([]);
  });
});
