// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, fireEvent, screen, within } from '@testing-library/react';
import { api, RunInProgressError } from '../../src/api';
import { useStore } from '../../src/store';
import type { RedactionResults } from '../../src/types';
import {
  at, conversion, deferred, mockEngine, press, readyFolder, readyPaste, renderApp, settle,
} from '../helpers/app';
import { deidDoc, deidResults, redactDoc, redactResults } from '../helpers/finishData';
import { deps } from '../helpers/screens';

const WAIT = 'The app is still finishing the last run. Wait for it to finish, then try again.';

let engine: ReturnType<typeof mockEngine>;
beforeEach(() => { engine = mockEngine(); });
afterEach(() => { vi.restoreAllMocks(); delete window.electronAPI; });

it('does not open the cancel question at the start of the next run', async () => {
  const first = deferred<RedactionResults>();
  engine.redact.mockReturnValueOnce(first.promise).mockReturnValue(new Promise(() => {}));
  readyFolder();
  renderApp();
  await press(/Black out and save/);
  await press(/^Cancel$/);
  expect(screen.getByRole('dialog')).toBeInTheDocument();
  await act(async () => first.reject(new Error('Redaction failed: x')));
  await press(/Black out and save/);
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
});

it.each(['redact', 'deidentify'] as const)('"Start again" never shows "Not finished" (%s)', async (mode) => {
  readyFolder(['/s/report.pdf'], mode);
  useStore.setState({ redactionResults: redactResults(), deidentifyResults: deidResults(), currentScreen: 'completion' });
  renderApp();
  await screen.findByTestId('verdict');
  fireEvent.click(screen.getByRole('button', { name: 'Start again' }));
  expect(screen.queryByText('Not finished')).not.toBeInTheDocument();
  await settle();
  expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('What would you like to do?');
});

describe('plain wording', () => {
  const reason = 'Conversion failed: soffice.bin: error 0x81a at /opt/libreoffice/program';
  const failed = () => conversion({
    pdf_files: ['/s/ok.pdf'], failed_conversions: [{ path: '/s/bad.docx', reason }], flagged_count: 1, total_files: 2,
  });

  it('keeps a raw conversion error behind "Technical detail"', async () => {
    vi.spyOn(api, 'processFolder').mockResolvedValue(failed());
    useStore.setState({ folderPath: '/s', studentName: 'Mei Li', currentScreen: 'conversion_status' });
    renderApp();
    expect(await screen.findByText(/could not be turned into a PDF/i)).toBeInTheDocument();
    const raw = screen.getByText(/0x81a/);
    expect(raw.closest('details')).not.toHaveAttribute('open');
    expect(raw.closest('details')).toHaveTextContent('Technical detail');
  });

  it('does the same when nothing was found', async () => {
    readyFolder();
    act(() => {
      useStore.getState().setConversionResults(failed());
      useStore.setState({ currentScreen: 'no_pii_found' });
    });
    renderApp();
    expect(await screen.findByText(/could not be turned into a PDF/i)).toBeInTheDocument();
    expect(screen.getByText(/0x81a/).closest('details')).toHaveTextContent('Technical detail');
  });

  it('says "Added by you", never "Manual"', async () => {
    readyFolder();
    act(() => useStore.getState().addManualMatch('/s/report.pdf', {
      ...useStore.getState().detectionResults!.documents[0].matches[0], text: 'Ana', category: 'Manual', source: 'manual',
    }, 1));
    renderApp();
    expect(await screen.findByText('Added by you')).toBeInTheDocument();
    expect(screen.queryByText('Manual')).not.toBeInTheDocument();
    await press(/Black out and save/);
    await settle();
    await press(/report\.pdf/);
    expect(screen.getByText('Added by you')).toBeInTheDocument();
    expect(screen.queryByText('Manual')).not.toBeInTheDocument();
  });

  it.each([
    ['redact', 'leftovers', ['Mei'], []], ['redact', 'possible names', [], ['Priya']],
    ['deidentify', 'possible names', [], ['Priya']],
  ] as const)('suggests an UNVERIFIED file name for a %s paste with %s', async (mode, _w, leftovers, names) => {
    const save = vi.fn<(suggested: string, kind: string) => Promise<null>>(async () => null);
    vi.spyOn(api, 'cleanText').mockResolvedValue({
      text: 'x', replacements: 1, leftovers: [...leftovers], key_entries: [], ambiguity_notes: [],
      leftover_name_warnings: [...names],
    });
    readyPaste(mode);
    renderApp();
    await press(/in my text|out my text/);
    await settle();
    window.electronAPI = { saveFileAs: save } as unknown as Window['electronAPI'];
    await press(/^Save as/);
    expect(save.mock.calls[0][0]).toContain('UNVERIFIED');
  });
});

describe('other files with a similar name', () => {
  const text = 'Another file, report_redacted.pdf, with a similar name is also in this folder. This run did not make it, and it may hide less. Send the new file.';
  const earlier = {
    earlier_output_exists: true, earlier_output_name: 'report_redacted.pdf', earlier_output_names: ['report_redacted.pdf'],
  };

  it.each(['redact', 'deidentify'] as const)('are named, on the card too, and are never plain green (%s)', async (mode) => {
    readyFolder(['/s/report.pdf'], mode);
    useStore.setState({
      redactionResults: redactResults([redactDoc(earlier)]), deidentifyResults: deidResults([deidDoc(earlier)]),
      currentScreen: 'completion',
    });
    renderApp();
    const verdict = await screen.findByTestId('verdict');
    expect(verdict).toHaveAttribute('data-tone', 'warning');
    expect(verdict).toHaveTextContent('Checked, with gaps');
    const share = screen.getByRole('region', { name: 'Before you share' });
    const item = within(share).getByText(text, { exact: false }).closest('[data-level]');
    expect(item).toHaveAttribute('data-level', 'warning');
    expect(screen.getAllByText(text, { exact: false })).toHaveLength(2);
    expect(screen.getByText('Similar file present')).toBeInTheDocument();
  });

  it('names every one of them', async () => {
    readyFolder();
    useStore.setState({
      redactionResults: redactResults([redactDoc({ ...earlier, earlier_output_names: ['one.pdf', 'two.pdf'] })]),
      currentScreen: 'completion',
    });
    renderApp();
    expect(await screen.findAllByText(/Other files, one\.pdf and two\.pdf, with similar names are also in this folder/)).toHaveLength(2);
  });
});

it('shows why the scanned-page reader is not working', async () => {
  vi.spyOn(api, 'checkDependencies').mockResolvedValue(deps({ tesseract_ok: false, tesseract_message: 'Tesseract is not responding' }));
  useStore.setState({ currentScreen: 'setup' });
  const view = renderApp();
  expect(await screen.findByText(/Tesseract is not responding/)).toBeInTheDocument();
  view.unmount();
  vi.spyOn(api, 'processFolder').mockResolvedValue(conversion());
  useStore.setState({ folderPath: '/s', studentName: 'Mei Li', currentScreen: 'conversion_status' });
  renderApp();
  expect(await screen.findByText(/Tesseract is not responding/)).toBeInTheDocument();
});

describe('a run is still finishing', () => {
  it('says to wait, and lets the user try preparing again', async () => {
    const prepare = vi.spyOn(api, 'processFolder').mockRejectedValueOnce(new RunInProgressError()).mockResolvedValue(conversion());
    useStore.setState({ folderPath: '/s', studentName: 'Mei Li', currentScreen: 'conversion_status' });
    renderApp();
    expect(await screen.findByText(WAIT)).toBeInTheDocument();
    expect(screen.queryByText(/could not be prepared/)).not.toBeInTheDocument();
    await press(/Try again/);
    expect(await screen.findByRole('button', { name: /Find personal/ })).toBeInTheDocument();
    expect(prepare).toHaveBeenCalledTimes(2);
  });

  it('says to wait when searching or adding an item', async () => {
    engine.detect.mockRejectedValue(new RunInProgressError());
    vi.spyOn(api, 'processFolder').mockResolvedValue(conversion({ pdf_files: ['/s/a.pdf'] }));
    useStore.setState({ folderPath: '/s', studentName: 'Mei Li', currentScreen: 'conversion_status' });
    const view = renderApp();
    await press(/Find personal/);
    expect(await screen.findByText(WAIT)).toBeInTheDocument();
    expect(at()).toBe('conversion_status');
    view.unmount();

    vi.spyOn(api, 'addManualPII').mockRejectedValue(new RunInProgressError());
    readyFolder();
    useStore.setState({ currentScreen: 'document_review', error: null });
    renderApp();
    fireEvent.change(await screen.findByLabelText('Text to remove'), { target: { value: 'Ana Bell' } });
    await press(/^Add$/);
    expect(await screen.findByText(WAIT, { exact: false })).toBeInTheDocument();
  });

  it('starts over without a word when the engine will clear its memory later', async () => {
    const discard = vi.spyOn(api, 'discardDetection').mockResolvedValue({ discarded: 0, pending: true });
    readyFolder();
    useStore.setState({ redactionResults: redactResults(), currentScreen: 'completion' });
    renderApp();
    await press(/^Start again$/);
    await settle();
    expect(discard).toHaveBeenCalledOnce();
    expect(useStore.getState().error).toBeNull();
  });
});
