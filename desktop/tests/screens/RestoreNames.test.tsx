// @vitest-environment jsdom
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import App from '../../src/App';
import RestoreNames from '../../src/pages/RestoreNames';
import ModeSelection from '../../src/pages/ModeSelection';
import DeidentifyCompletion from '../../src/pages/DeidentifyCompletion';
import PasteCompletion from '../../src/pages/PasteCompletion';
import { useStore } from '../../src/store';
import { api } from '../../src/api';
import { clearSensitive, holdSensitive } from '../../src/lib/pasteResult';
import { axeViolations } from '../helpers/a11y';
import { deps } from '../helpers/screens';
import { deidResults } from '../helpers/finishData';

const KEY = '[Student] = Mei Li\n[Parent 1] = Grace Young\n[Speech pathologist] = Zachary Quillfeather';
const NAMES = ['Mei Li', 'Grace Young', 'Zachary Quillfeather'];

beforeEach(() => {
  vi.spyOn(api, 'discardDetection').mockResolvedValue({ discarded: 0 });
  vi.spyOn(api, 'checkDependencies').mockResolvedValue(deps());
  useStore.getState().reset();
  clearSensitive();
  localStorage.clear();
  sessionStorage.clear();
});
afterEach(() => vi.restoreAllMocks());

const keyFile = (text: string, name = 'DO-NOT-UPLOAD-name-key.txt') =>
  new File([text], name, { type: 'text/plain' });
const chooser = () => screen.getByLabelText(/choose the name key file/i);
const answerBox = () => screen.getByRole('textbox', { name: /the ai’s answer/i });
const resultBox = () => screen.getByRole('textbox', { name: /your answer with the names back/i });
const go = () => screen.getByRole('button', { name: /^put the names back$/i });

async function loadKey(user: ReturnType<typeof userEvent.setup>, text = KEY) {
  await user.upload(chooser(), keyFile(text));
  await screen.findByText(/name key loaded/i);
}

async function restore(user: ReturnType<typeof userEvent.setup>, answer: string) {
  await user.click(answerBox());
  await user.paste(answer);
  await user.click(go());
  await screen.findByRole('heading', { name: /your answer with the names back/i });
}

describe('RestoreNames: the whole flow', () => {
  it('loads a key file, restores the answer and announces the summary', async () => {
    const user = userEvent.setup();
    const { container } = render(<RestoreNames />);
    await loadKey(user);
    expect(screen.getByText(/holds 3 names/i)).toBeInTheDocument();
    expect(container).not.toHaveTextContent('Mei Li');
    await restore(user, '[Student] met [Parent 1]. [Student] smiled.');
    expect(resultBox()).toHaveValue('Mei Li met Grace Young. Mei Li smiled.');
    expect(screen.getByRole('heading', { name: /your answer with the names back/i })).toHaveFocus();
    expect(screen.getAllByText('3 labels turned back into names.').length).toBe(2); // seen and spoken
    expect(screen.getByText(/do not paste it back into an ai tool/i)).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('shows the names only when asked', async () => {
    const user = userEvent.setup();
    const { container } = render(<RestoreNames />);
    await loadKey(user);
    await user.click(screen.getByText('Show the names'));
    expect(container).toHaveTextContent('Grace Young');
  });

  it('accepts a pasted key, and can be worked from the keyboard', async () => {
    const user = userEvent.setup();
    render(<RestoreNames />);
    await user.click(screen.getByRole('textbox', { name: /or paste the name key/i }));
    await user.paste(KEY);
    await user.tab();
    expect(screen.getByRole('button', { name: /use this key/i })).toHaveFocus();
    await user.keyboard('{Enter}');
    expect(screen.getByText(/name key loaded/i)).toBeInTheDocument();
  });

  it('uses the key still held from pasted text', async () => {
    holdSensitive({
      key_entries: [{ label: '[Student]', real_name: 'Mei Li' }],
      ambiguity_notes: [], leftover_name_warnings: [],
    });
    const user = userEvent.setup();
    render(<RestoreNames />);
    await user.click(screen.getByRole('button', { name: /use the key from the text you just cleaned/i }));
    await restore(user, '[Student]');
    expect(resultBox()).toHaveValue('Mei Li');
    expect(screen.getAllByText('1 label turned back into a name.').length).toBe(2);
  });

  it('does not offer a pasted-text key when none is held', () => {
    render(<RestoreNames />);
    expect(screen.queryByRole('button', { name: /text you just cleaned/i })).not.toBeInTheDocument();
  });

  it('copies the result, and only the result', async () => {
    const user = userEvent.setup();
    render(<RestoreNames />);
    await loadKey(user);
    await restore(user, '[Student]');
    await user.click(screen.getByRole('button', { name: /copy the answer/i }));
    expect(await navigator.clipboard.readText()).toBe('Mei Li');
    expect(screen.getByRole('button', { name: /copied/i })).toBeInTheDocument();
  });

  it('saves the result as a text file made on this computer', async () => {
    const blobs: Blob[] = [];
    URL.createObjectURL = vi.fn((b) => { blobs.push(b as Blob); return 'blob:x'; });
    URL.revokeObjectURL = vi.fn();
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      expect(this.download).toBe('DO-NOT-UPLOAD-answer-with-names.txt');
    });
    const user = userEvent.setup();
    render(<RestoreNames />);
    await loadKey(user);
    await restore(user, '[Student]');
    await user.click(screen.getByRole('button', { name: /save as a text file/i }));
    expect(click).toHaveBeenCalledTimes(1);
    const reader = new FileReader();
    const saved = new Promise((res) => { reader.onload = () => res(reader.result); });
    reader.readAsText(blobs[0]);
    expect(await saved).toBe('Mei Li');
  });

  it('removes an old result when the answer or the key changes', async () => {
    const user = userEvent.setup();
    render(<RestoreNames />);
    await loadKey(user);
    await restore(user, '[Student]');
    await user.type(answerBox(), '!');
    expect(screen.queryByRole('textbox', { name: /names back/i })).not.toBeInTheDocument();
    await user.click(go());
    await user.click(screen.getByRole('button', { name: /use a different key/i }));
    expect(screen.queryByRole('textbox', { name: /names back/i })).not.toBeInTheDocument();
  });

  it('starts again with nothing left behind', async () => {
    const user = userEvent.setup();
    const { container } = render(<RestoreNames />);
    await loadKey(user);
    await restore(user, '[Student]');
    await user.click(screen.getByRole('button', { name: /start again/i }));
    expect(answerBox()).toHaveValue('');
    expect(chooser()).toBeInTheDocument();
    expect(container).not.toHaveTextContent('Mei Li');
  });
});

describe('RestoreNames: warnings and problems', () => {
  it('warns about unknown labels, labels without brackets and ones that cannot be turned back', async () => {
    const user = userEvent.setup();
    const { container } = render(<RestoreNames />);
    await loadKey(user);
    await restore(user, '[Student] [Teacher 3] rang [phone]. Parent 1 agreed.');
    expect(screen.getByText('Labels that are not in this key')).toBeInTheDocument();
    expect(container).toHaveTextContent('[Teacher 3]');
    expect(screen.getByText('Check these: written without brackets')).toBeInTheDocument();
    expect(container).toHaveTextContent('Parent 1 agreed.');
    expect(screen.getByText('Some labels cannot be turned back')).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('lists labels mixed with other words, and does not call them missing', async () => {
    const user = userEvent.setup();
    const { container } = render(<RestoreNames />);
    await loadKey(user);
    await restore(user, '[Student] is well. [Parent 1 (mother)] agreed.');
    expect(screen.getByText('Check these: a label mixed with other words')).toBeInTheDocument();
    expect(screen.getByRole('list', { name: 'Labels mixed with other words' })).toHaveTextContent('[Parent 1 (mother)], 1 time: “');
    expect(screen.getByText(/In the key but not in this answer/)).not.toHaveTextContent('[Parent 1]');
    expect(screen.getAllByRole('status').map((e) => e.textContent).join(' ')).toMatch(/1 label turned back into a name\. Some labels need checking\./);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('says so when the answer holds no labels', async () => {
    const user = userEvent.setup();
    render(<RestoreNames />);
    await loadKey(user);
    await restore(user, 'Nothing to see here.');
    expect(screen.getAllByText('No labels were turned back into names.').length).toBe(2);
    expect(resultBox()).toHaveValue('Nothing to see here.');
  });

  it.each([
    ['another file', 'Dear family, see you Tuesday.', /does not look like a name key/i],
    ['an empty file', '', /that file is empty/i],
    ['a key with no names', 'LABEL  ->  REAL NAME\n-----\n', /holds no names/i],
    ['a file far too big to be a key', 'x'.repeat(1_100_000), /too big to be a name key/i],
  ])('explains %s', async (_what, text, message) => {
    const user = userEvent.setup();
    const { container } = render(<RestoreNames />);
    await user.upload(chooser(), keyFile(text));
    expect(await screen.findByText(message)).toBeInTheDocument();
    expect(screen.queryByText(/name key loaded/i)).not.toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('explains a file that cannot be read', async () => {
    vi.spyOn(FileReader.prototype, 'readAsText').mockImplementation(function (this: FileReader) {
      this.onerror?.(new ProgressEvent('error') as ProgressEvent<FileReader>);
    });
    const user = userEvent.setup();
    render(<RestoreNames />);
    await user.upload(chooser(), keyFile(KEY));
    expect(await screen.findByText(/could not be read/i)).toBeInTheDocument();
  });

  it('says when a label had two names and was left alone', async () => {
    const user = userEvent.setup();
    render(<RestoreNames />);
    await loadKey(user, `${KEY}\n[Student] = Grace Young`);
    expect(screen.getByText(/more than one name/i)).toHaveTextContent('[Student]');
  });

  it('never says a damaged key is loaded without saying which lines were not read', async () => {
    const user = userEvent.setup();
    const { container } = render(<RestoreNames />);
    await loadKey(user, 'LABEL  ->  REAL NAME\n------\n[Student]  ->  Mei\nLi\n[Parent 1]  ->\n[Parent 2]  ->  Daniel Li');
    expect(screen.getByText(/name key loaded/i)).toHaveTextContent('it holds 2 names, but 2 lines could not be read');
    expect(screen.getByText('2 lines in this key could not be read')).toBeInTheDocument();
    expect(container).toHaveTextContent('Lines 4 and 5.');
    expect(await axeViolations(container)).toEqual([]);
  });

  it('asks for whatever is missing', async () => {
    const user = userEvent.setup();
    render(<RestoreNames />);
    await user.click(go());
    expect(screen.getByText('Add the name key first (step 1).')).toBeInTheDocument();
    expect(screen.getByText('Paste the AI’s answer first.')).toBeInTheDocument();
  });
});

describe('RestoreNames: privacy and getting there', () => {
  it('leaves no name in the store or browser storage after leaving the page', async () => {
    const log = [vi.spyOn(console, 'log'), vi.spyOn(console, 'warn'), vi.spyOn(console, 'error')];
    const user = userEvent.setup();
    const { unmount, container } = render(<RestoreNames />);
    await loadKey(user);
    await restore(user, '[Student] [Parent 1] [Speech pathologist]');
    const everything = () => JSON.stringify([useStore.getState(), { ...localStorage }, { ...sessionStorage }]);
    for (const name of NAMES) expect(everything()).not.toContain(name); // while on the page
    unmount();
    for (const name of NAMES) {
      expect(everything()).not.toContain(name);
      expect(container).not.toHaveTextContent(name);
      expect(document.body.innerHTML).not.toContain(name);
      expect(JSON.stringify(log.map((l) => l.mock.calls))).not.toContain(name);
    }
    render(<RestoreNames />);
    expect(answerBox()).toHaveValue('');
    expect(screen.queryByText(/name key loaded/i)).not.toBeInTheDocument();
  });

  it('goes back to the first screen, or to the results it came from', async () => {
    const user = userEvent.setup();
    useStore.getState().navigateTo('restore_names');
    const first = render(<RestoreNames />);
    await user.click(screen.getByRole('button', { name: /back to the start/i }));
    expect(useStore.getState().currentScreen).toBe('mode_selection');
    first.unmount();
    useStore.getState().setInputMode('paste');
    useStore.getState().setPasteOutput({ text: '[Student]', replacements: 1, leftovers: [] });
    render(<RestoreNames />);
    await user.click(screen.getByRole('button', { name: /back to your results/i }));
    expect(useStore.getState().currentScreen).toBe('completion');
  });

  it('is reached from the first screen without choosing documents', async () => {
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole('button', { name: /put names back into an ai answer/i }));
    expect(await screen.findByRole('heading', { name: 'Put names back' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^change$/i })).not.toBeInTheDocument();
    expect(useStore.getState().folderPath).toBe('');
  });

  it('is linked from the finished-files screen', async () => {
    useStore.getState().setDeidentifyResults(deidResults());
    const user = userEvent.setup();
    render(<DeidentifyCompletion />);
    await user.click(screen.getByRole('button', { name: /put the names back/i }));
    expect(useStore.getState().currentScreen).toBe('restore_names');
  });

  it('is linked from the pasted-text screen in de-identify mode only', async () => {
    useStore.getState().setPasteOutput({ text: '[Student]', replacements: 1, leftovers: [] });
    const user = userEvent.setup();
    const redact = render(<PasteCompletion />);
    expect(screen.queryByRole('button', { name: /put the names back/i })).not.toBeInTheDocument();
    redact.unmount();
    useStore.setState({ workflowMode: 'deidentify' });
    render(<PasteCompletion />);
    await user.click(screen.getByRole('button', { name: /put the names back/i }));
    expect(useStore.getState().currentScreen).toBe('restore_names');
  });

  it('keeps the two main choices first on the first screen', async () => {
    const user = userEvent.setup();
    render(<ModeSelection />);
    await user.tab();
    await user.tab();
    await user.tab();
    expect(screen.getByRole('button', { name: /put names back/i })).toHaveFocus();
  });
});
