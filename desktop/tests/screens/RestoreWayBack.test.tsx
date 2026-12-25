// @vitest-environment jsdom
/** The way back from "Put names back", and what the sidebar shows there. */
import { it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, screen, within } from '@testing-library/react';
import { useStore } from '../../src/store';
import { axeViolations } from '../helpers/a11y';
import { deidResults } from '../helpers/finishData';
import { at, goTo, mockEngine, press, readyFolder, renderApp, settle } from '../helpers/app';

const store = () => useStore.getState();
beforeEach(() => { mockEngine(); });
afterEach(() => vi.restoreAllMocks());

/** A finished folder run is still in the store when this is opened. */
const finishedFolder = async () => {
  readyFolder(['/s/report.pdf'], 'deidentify');
  store().setDeidentifyResults(deidResults());
  renderApp();
  await settle();
};

it('goes back to a finished run', async () => {
  await finishedFolder();
  await goTo('restore_names');
  await press(/back to your results/i);
  await settle();
  expect(at()).toBe('completion');
  expect(screen.queryByText(/not finished/i)).not.toBeInTheDocument();
});

it('goes to the start when the result belongs to another kind of input', async () => {
  await finishedFolder();
  act(() => store().setInputMode('paste'));
  await goTo('restore_names');
  expect(screen.queryByRole('button', { name: /back to your results/i })).not.toBeInTheDocument();
  await press(/back to the start/i);
  await settle();
  expect(at()).toBe('mode_selection');
});

it('shows this page alone in the sidebar, with a way back to the start', async () => {
  const { container } = renderApp();
  await goTo('restore_names');
  const side = screen.getByRole('complementary');
  expect(within(side).queryByRole('navigation', { name: 'Progress' })).not.toBeInTheDocument();
  const nav = within(side).getByRole('navigation', { name: 'Where you are' });
  expect(within(nav).getAllByRole('listitem')).toHaveLength(1);
  expect(within(nav).getByRole('listitem')).toHaveTextContent('Put names back');
  expect(within(nav).getByRole('listitem')).toHaveAttribute('aria-current', 'page');
  expect(side).not.toHaveTextContent(/Convert|Review findings|Complete/);
  expect(await axeViolations(container)).toEqual([]);
  await press(/^Back to start$/);
  await settle();
  expect(at()).toBe('mode_selection');
  expect(screen.getByRole('navigation', { name: 'Progress' })).toBeInTheDocument();
});
