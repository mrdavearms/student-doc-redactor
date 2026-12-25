// @vitest-environment jsdom
/** Leaving a paste result takes the names, the key and the findings with it. */
import { it, expect, vi, beforeEach, afterEach } from 'vitest';
import { screen } from '@testing-library/react';
import { api } from '../../src/api';
import { hasSensitive } from '../../src/lib/pasteResult';
import { useStore } from '../../src/store';
import { at, mockEngine, press, readyPaste, renderApp, settle } from '../helpers/app';

const finished = async () => {
  vi.spyOn(api, 'cleanText').mockResolvedValue({
    text: '[Student] was sad about home', replacements: 1, leftovers: [],
    key_entries: [{ label: '[Student]', real_name: 'Mei Li' }], ambiguity_notes: [], leftover_name_warnings: [],
  });
  readyPaste('deidentify');
  renderApp();
  await press(/Replace names in my text/);
  await settle();
  expect(at()).toBe('completion');
  expect(hasSensitive()).toBe(true);
};
beforeEach(() => { mockEngine(); });
afterEach(() => vi.restoreAllMocks());

const nothingKept = () => {
  const s = useStore.getState();
  expect(hasSensitive()).toBe(false);
  expect(s.pasteOutput).toBeNull();
  expect(s.detectionResults).toBeNull();
  expect(s.userSelections).toEqual({});
};

it('"Clean another" clears the old findings', async () => {
  await finished();
  await press(/Clean another/);
  await settle();
  nothingKept();
  expect(useStore.getState().pastedText).toBe('');
  await press(/^change$/);
  await settle();
  expect(screen.queryByRole('button', { name: /Never mind/ })).not.toBeInTheDocument();
});

it('"change" clears them too', async () => {
  await finished();
  await press(/^change$/);
  await settle();
  nothingKept();
  expect(screen.queryByRole('button', { name: /Never mind/ })).not.toBeInTheDocument();
});

it('does not pull the user back if they left while "Clean another" was finishing', async () => {
  await finished();
  let answer!: (v: { discarded: boolean }) => void;
  vi.spyOn(api, 'discardText').mockReturnValue(new Promise((r) => { answer = r; }));
  await press(/Clean another/);
  if (at() === 'completion') useStore.getState().navigateTo('mode_selection');
  const here = at();
  answer({ discarded: true });
  await settle();
  expect(at()).toBe(here);
});
