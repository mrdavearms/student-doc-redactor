// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, act, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import FinalConfirmation from '../../src/pages/FinalConfirmation';
import PasteCompletion from '../../src/pages/PasteCompletion';
import RedactionProgress from '../../src/components/RedactionProgress';
import { useStore } from '../../src/store';
import { api, RunInProgressError } from '../../src/api';
import { clearSensitive, holdSensitive, peekSensitive } from '../../src/lib/pasteResult';
import type { DeidentifyResults, RunProgress, RedactionResults } from '../../src/types';
import { axeViolations } from '../helpers/a11y';
import {
  conversion, deidDoc, deidResults, detection, redactDoc, redactResults,
} from '../helpers/finishData';

const setRunInProgress = vi.fn(() => Promise.resolve());
const idle: RunProgress = { running: false, phase: 'idle', document_index: 0, document_count: 0, page: null, page_count: null };

beforeEach(() => {
  setRunInProgress.mockClear();
  window.electronAPI = { setRunInProgress } as unknown as Window['electronAPI'];
  vi.spyOn(api, 'discardDetection').mockResolvedValue({ discarded: 0 });
  vi.spyOn(api, 'getRunProgress').mockResolvedValue(idle);
  useStore.getState().reset();
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  delete window.electronAPI;
});

function ready(names = ['a.pdf', 'b.pdf']) {
  useStore.setState({
    currentScreen: 'final_confirmation', folderPath: '/s', studentName: 'Mei Li',
    detectionResults: detection(names), conversionResults: conversion(),
    userSelections: Object.fromEntries(names.map((n) => [`/s/${n}_0`, true])),
  });
  useStore.getState().keepDetectionForCurrentFiles(); // the search was for these
}

const flags = () => setRunInProgress.mock.calls.map((c) => (c as unknown as [boolean])[0]);

describe('FinalConfirmation', () => {
  it('says what will happen and names the action', async () => {
    ready();
    useStore.setState({ workflowMode: 'deidentify' });
    const { container } = render(<FinalConfirmation />);
    expect(screen.getByRole('button', { name: 'Replace names and save' })).toBeEnabled();
    expect(screen.getByText('Name key saved to')).toBeInTheDocument();
    expect(screen.getByText('/s/deidentified')).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('warns about pages that could not be read', () => {
    ready(['a.pdf']);
    const d = detection(['a.pdf']);
    d.documents[0] = { ...d.documents[0], unread_pages: [3], not_fully_checked: true };
    useStore.setState({ detectionResults: d });
    render(<FinalConfirmation />);
    expect(screen.getByText('a.pdf: page 3 could not be read in full.')).toBeInTheDocument();
  });

  it('keeps the shell flag on until the run ends, then goes to completion', async () => {
    ready();
    let finish!: (r: RedactionResults) => void;
    vi.spyOn(api, 'redact').mockReturnValue(new Promise((r) => { finish = r; }));
    render(<FinalConfirmation />);
    await userEvent.click(screen.getByRole('button', { name: 'Black out and save' }));
    expect(flags()).toEqual([true]);
    expect(screen.getByRole('heading', { name: 'Blacking out' })).toBeInTheDocument();
    await act(async () => finish(redactResults()));
    expect(flags()).toEqual([true, false]);
    expect(useStore.getState().currentScreen).toBe('completion');
  });

  it('clears the flag only when the request settles, even if the screen has gone', async () => {
    ready();
    let fail!: (e: Error) => void;
    vi.spyOn(api, 'redact').mockReturnValue(new Promise((_r, j) => { fail = j; }));
    const view = render(<FinalConfirmation />);
    await userEvent.click(screen.getByRole('button', { name: 'Black out and save' }));
    view.unmount();
    expect(flags()).toEqual([true]);
    await act(async () => fail(new Error('boom')));
    expect(flags()).toEqual([true, false]);
  });

  it('says so when another run is still going', async () => {
    ready();
    vi.spyOn(api, 'redact').mockRejectedValue(new RunInProgressError());
    const { container } = render(<FinalConfirmation />);
    await userEvent.click(screen.getByRole('button', { name: 'Black out and save' }));
    expect(await screen.findByText(/still finishing the last run/)).toBeInTheDocument();
    expect(flags()).toEqual([true, false]);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('after Cancel says what was and was not written', async () => {
    ready(['a.pdf', 'b.pdf', 'c.pdf']);
    let finish!: (r: RedactionResults) => void;
    vi.spyOn(api, 'redact').mockReturnValue(new Promise((r) => { finish = r; }));
    const cancel = vi.spyOn(api, 'cancelRedaction').mockResolvedValue({ status: 'ok' });
    const cleanup = vi.spyOn(api, 'cleanup').mockResolvedValue({ deleted: [], failed: [] });
    const { container } = render(<FinalConfirmation />);
    await userEvent.click(screen.getByRole('button', { name: 'Black out and save' }));
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    await userEvent.click(screen.getByRole('button', { name: 'Stop the run' }));
    expect(cancel).toHaveBeenCalled();
    await act(async () => finish(redactResults([redactDoc({ document_name: 'a.pdf' })], { total_documents: 3, cancelled: true })));
    expect(screen.getByText(/1 of 3 documents were written/)).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Written (1)' })).toBeInTheDocument();
    expect(screen.getByRole('list', { name: 'Not written: the run stopped first' })).toHaveTextContent('b.pdfc.pdf');
    expect(flags()).toEqual([true, false]);
    expect(await axeViolations(container)).toEqual([]);
    await userEvent.click(screen.getByRole('button', { name: /delete the files from this run/i }));
    expect(cleanup).toHaveBeenCalledWith('/s/redacted', ['/s/redacted/a.pdf']);
    expect(await screen.findByText('The files written by this run were deleted.')).toBeInTheDocument();
  });

  const cancelRun = async (finishWith: () => Promise<void>) => {
    vi.spyOn(api, 'cancelRedaction').mockResolvedValue({ status: 'ok' });
    await userEvent.click(screen.getByRole('button', { name: /and save$/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    await userEvent.click(screen.getByRole('button', { name: 'Stop the run' }));
    await act(finishWith);
  };

  it('gives files from a cancelled run the same scrutiny as a finished one', async () => {
    ready(['a.pdf', 'b.pdf', 'c.pdf', 'd.pdf']);
    let finish!: (r: RedactionResults) => void;
    vi.spyOn(api, 'redact').mockReturnValue(new Promise((r) => { finish = r; }));
    const { container } = render(<FinalConfirmation />);
    await cancelRun(async () => finish(redactResults([
      redactDoc({ document_name: 'a.pdf', items_redacted: 0 }),
      redactDoc({ document_name: 'b.pdf', ocr_warnings: ['1 item was found on scanned pages. Look at those pages before sharing.'] }),
      redactDoc({
        document_name: 'c.pdf', success: false, output_path: null, error_message: 'Redaction failed: boom',
        stale_output_exists: true, stale_output_warning: 'An OLDER c_redacted.pdf is still there.',
      }),
    ], { total_documents: 4, cancelled: true, ocr_warnings: [{ filename: 'b.pdf', count: 1 }] })));
    expect(screen.getByTestId('verdict')).toHaveAttribute('data-tone', 'danger');
    const share = screen.getByRole('region', { name: 'Before you share' });
    expect(share).toHaveTextContent('An OLDER c_redacted.pdf is still there.');
    expect(share).toHaveTextContent('b.pdf: 1 item was found on scanned pages.');
    expect(share).toHaveTextContent('Nothing was removed from some documents');
    const written = screen.getByRole('list', { name: 'Written' });
    expect(written).toHaveTextContent('a.pdf: look before sharing');
    expect(written).toHaveTextContent('b.pdf: look before sharing');
    expect(await axeViolations(container)).toEqual([]);
  });

  it('shows leftover names after a cancelled de-identify run', async () => {
    ready(['a.pdf', 'b.pdf']);
    useStore.setState({ workflowMode: 'deidentify' });
    let finish!: (r: DeidentifyResults) => void;
    vi.spyOn(api, 'deidentify').mockReturnValue(new Promise((r) => { finish = r; }));
    render(<FinalConfirmation />);
    await cancelRun(async () => finish(deidResults(
      [deidDoc({ document_name: 'a.pdf', leftover_name_warnings: ['Priya'] })],
      { total_documents: 2, cancelled: true },
    )));
    expect(screen.getByRole('region', { name: 'Before you share' })).toHaveTextContent('still contains "Priya"');
    expect(screen.getByRole('list', { name: 'Written' })).toHaveTextContent('look before sharing');
  });

  it('does not claim nothing was written when it could not check', async () => {
    ready();
    let fail!: (e: Error) => void;
    vi.spyOn(api, 'redact').mockReturnValue(new Promise((_r, j) => { fail = j; }));
    vi.spyOn(api, 'cancelRedaction').mockResolvedValue({ status: 'ok' });
    vi.spyOn(api, 'cleanupList').mockRejectedValue(new Error('gone'));
    render(<FinalConfirmation />);
    await userEvent.click(screen.getByRole('button', { name: 'Black out and save' }));
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    await userEvent.click(screen.getByRole('button', { name: 'Stop the run' }));
    await act(async () => fail(new Error('boom')));
    expect(await screen.findByText(/could not check what was written/)).toBeInTheDocument();
  });
});

describe('RedactionProgress', () => {
  const at = (over: Partial<RunProgress>): RunProgress => ({
    running: true, phase: 'redacting', document_index: 2, document_count: 5, page: 3, page_count: 10, ...over,
  });
  const tick = (ms = 1000) => act(() => vi.advanceTimersByTimeAsync(ms));
  const bars = () => screen.getAllByRole('progressbar').map((b) => b.getAttribute('aria-valuenow'));

  it('shows only what the engine reports, and no number when it reports none', async () => {
    vi.useFakeTimers();
    const poll = vi.spyOn(api, 'getRunProgress').mockResolvedValue(idle);
    const { container, unmount } = render(<RedactionProgress totalDocuments={5} />);
    await tick(0);
    expect(bars()).toEqual([null]);
    await tick(60_000); // time passing alone moves nothing
    expect(bars()).toEqual([null]);
    expect(container.textContent).not.toMatch(/%/);

    poll.mockResolvedValue(at({}));
    await tick();
    expect(screen.getByText('Document 2 of 5')).toBeInTheDocument();
    expect(screen.getByText('Page 3 of 10')).toBeInTheDocument();
    expect(screen.getByText('Blacking out…')).toBeInTheDocument();
    expect(bars()).toEqual(['1', '3']);

    poll.mockResolvedValue(at({ phase: 'checking', page: null, page_count: null }));
    await tick();
    expect(screen.getByText('Checking nothing was missed…')).toBeInTheDocument();
    expect(bars()).toEqual(['1']);

    // Finished: asking stops.
    poll.mockResolvedValue(idle);
    await tick();
    const calls = poll.mock.calls.length;
    await tick(10_000);
    expect(poll.mock.calls.length).toBe(calls);
    unmount();
  });

  it('stops asking when it is closed, and says when it cannot read progress', async () => {
    vi.useFakeTimers();
    const poll = vi.spyOn(api, 'getRunProgress').mockRejectedValue(new Error('down'));
    const { unmount } = render(<RedactionProgress totalDocuments={1} />);
    await tick(0);
    expect(screen.getByText(/can't read the progress/)).toBeInTheDocument();
    unmount();
    const calls = poll.mock.calls.length;
    await tick(10_000);
    expect(poll.mock.calls.length).toBe(calls);
  });

  it('has no accessibility violations', async () => {
    const { container } = render(<RedactionProgress totalDocuments={3} />);
    expect(await axeViolations(container)).toEqual([]);
  });
});

describe('PasteCompletion', () => {
  // Counts go in the store; the names themselves stay in lib/pasteResult.
  const show = (replacements = 2, checkByEye = false) => {
    const { leftovers, leftover_name_warnings } = peekSensitive();
    useStore.setState({
      inputMode: 'paste', workflowMode: 'deidentify',
      pasteOutput: {
        text: '[Student] reads.', replacements,
        leftoverCount: leftovers.length, possibleNameCount: leftover_name_warnings.length, checkByEye,
      },
    });
    return render(<PasteCompletion />);
  };
  const hold = (names: string[] = [], leftovers: string[] = []) => holdSensitive({
    leftovers,
    key_entries: [{ label: '[Student]', real_name: 'Mei Li' }], ambiguity_notes: [], leftover_name_warnings: names,
  });
  const tone = () => screen.getByTestId('verdict').getAttribute('data-tone');

  it('keeps the text and the key in separate boxes with separate copy buttons', async () => {
    const user = userEvent.setup();
    hold();
    const { container } = show();
    expect(tone()).toBe('success');
    const safe = screen.getByRole('textbox', { name: 'De-identified text' });
    expect(safe).not.toHaveDisplayValue(/Mei Li/);
    expect(container.querySelector('details')).not.toHaveAttribute('open');
    await user.click(screen.getByRole('button', { name: 'Copy text' }));
    expect(await screen.findByText('Text copied.')).toBeInTheDocument();
    expect(await navigator.clipboard.readText()).toBe('[Student] reads.');
    await user.click(screen.getByText('Name key: keep this private'));
    await user.click(screen.getByRole('button', { name: 'Copy key' }));
    await waitFor(async () => expect(await navigator.clipboard.readText()).toBe('[Student] = Mei Li'));
    expect(await axeViolations(container)).toEqual([]);
  });

  it('asks for a look when a name may be spelt out, and marks the file name', async () => {
    const user = userEvent.setup();
    const saveFileAs = vi.fn().mockResolvedValue(null);
    window.electronAPI = { setRunInProgress, saveFileAs } as unknown as Window['electronAPI'];
    hold();
    show(2, true);
    expect(tone()).toBe('warning');
    expect(screen.getByText('A name may be spelt out letter by letter')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Save as .txt' }));
    expect(saveFileAs).toHaveBeenCalledWith('cleaned-text.UNVERIFIED.txt', 'txt');
  });

  it('says the text was saved, and not after a save that failed', async () => {
    const user = userEvent.setup();
    const saveFileAs = vi.fn().mockResolvedValue('/s/clean copy.txt');
    window.electronAPI = { setRunInProgress, saveFileAs } as unknown as Window['electronAPI'];
    vi.spyOn(api, 'saveText').mockResolvedValueOnce({ unsupported_characters: [] } as never).mockRejectedValueOnce(new Error('no'));
    hold();
    show();
    await user.click(screen.getByRole('button', { name: 'Save as .txt' }));
    expect(await screen.findByText('Saved as clean copy.txt')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Save as .txt' }));
    await waitFor(() => expect(screen.queryByText(/Saved as/)).not.toBeInTheDocument());
  });

  it('is red with leftovers', async () => {
    hold(['Priya'], ['Mei']);
    const { container } = show();
    expect(tone()).toBe('danger');
    expect(screen.getByRole('region', { name: 'Before you share' })).toHaveTextContent('"Priya"');
    expect(await axeViolations(container)).toEqual([]);
  });

  it.each<[string, () => void]>([
    ['possible names', () => hold(['Priya'])],
    ['no answer about names', () => clearSensitive()],
  ])('is amber with %s', (_n, set) => {
    set();
    show();
    expect(tone()).toBe('warning');
  });
});
