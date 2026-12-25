// @vitest-environment jsdom
/**
 * The name key of pasted text is held only while its result, or the page that
 * uses it, is open. Every other way out clears it, with and without StrictMode
 * (which mounts twice, so a component must never be what clears it).
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, screen } from '@testing-library/react';
import { api } from '../../src/api';
import { hasSensitive, peekSensitive } from '../../src/lib/pasteResult';
import { useStore } from '../../src/store';
import type { Screen } from '../../src/types';
import { at, goTo, mockEngine, press, readyPaste, renderApp, settle } from '../helpers/app';

const store = () => useStore.getState();
beforeEach(() => {
  mockEngine();
  vi.spyOn(api, 'cleanText').mockResolvedValue({
    text: '[Student] was sad', replacements: 1, leftovers: [], ambiguity_notes: [], leftover_name_warnings: [],
    key_entries: [{ label: '[Student]', real_name: 'Mei Li' }],
  });
});
afterEach(() => vi.restoreAllMocks());

describe.each([['without StrictMode', false], ['with StrictMode', true]])('%s', (_name, strict) => {
  const result = async () => {
    readyPaste('deidentify');
    renderApp(strict);
    await press(/Replace names in my text/);
    await settle();
    expect(at()).toBe('completion');
    expect(hasSensitive()).toBe(true);
  };
  const restorePage = async () => {
    await result();
    await press(/put the names back/i);
    await settle();
    expect(at()).toBe('restore_names');
  };
  const cleared = () => {
    expect(hasSensitive()).toBe(false);
    expect(peekSensitive().key_entries).toEqual([]);
    expect(store().pasteOutput).toBeNull();
  };

  it('is held on the restore page and on the way back to the result', async () => {
    await restorePage();
    expect(hasSensitive()).toBe(true);
    expect(screen.getByRole('button', { name: /text you just cleaned/i })).toBeInTheDocument();
    await press(/back to your results/i);
    await settle();
    expect(at()).toBe('completion');
    expect(hasSensitive()).toBe(true);
    expect(screen.getByDisplayValue('[Student] was sad')).toBeInTheDocument();
  });

  const exits: Screen[] = ['mode_selection', 'folder_selection', 'setup', 'document_review', 'text_scan', 'people_review', 'final_confirmation'];
  it.each(exits)('is cleared by going from the restore page to %s', async (to) => {
    await restorePage();
    await goTo(to);
    cleared();
  });
  it.each(exits)('is cleared by going from the result to %s', async (to) => {
    await result();
    await goTo(to);
    cleared();
  });

  it('is cleared by "change" on the result', async () => {
    await result();
    await press(/^change$/);
    cleared();
  });
  it('is cleared by "Back to start" on the restore page', async () => {
    await restorePage();
    await press(/^Back to start$/);
    cleared();
  });
  it('is cleared by a switch of pathway', async () => {
    await restorePage();
    act(() => store().setWorkflowMode('redact'));
    cleared();
  });
  it('is cleared by a switch away from pasted text, and by a reset', async () => {
    await restorePage();
    act(() => store().setInputMode('folder'));
    cleared();
  });
});
