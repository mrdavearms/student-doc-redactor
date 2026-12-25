// @vitest-environment jsdom
/** Choosing a key file: late reads, focus and what is announced. */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import RestoreNames from '../../src/pages/RestoreNames';
import { api } from '../../src/api';
import { useStore } from '../../src/store';
import { clearSensitive, holdSensitive } from '../../src/lib/pasteResult';

beforeEach(() => {
  vi.spyOn(api, 'discardDetection').mockResolvedValue({ discarded: 0 });
  useStore.getState().reset();
});
afterEach(() => vi.restoreAllMocks());

const chooser = () => screen.getByLabelText(/choose the name key file/i);
const answerBox = () => screen.getByRole('textbox', { name: /the ai’s answer/i });
const file = (text: string, name: string) => new File([text], name, { type: 'text/plain' });
const announced = () => screen.getAllByRole('status').map((e) => e.textContent).join(' ');
const putBack = async (user: ReturnType<typeof userEvent.setup>) => {
  await user.click(screen.getByRole('button', { name: /^put the names back$/i }));
  return (screen.getByRole('textbox', { name: /your answer with/i }) as HTMLTextAreaElement).value;
};

describe('a slow read', () => {
  /** Holds every read until the test finishes it. */
  function slowReads() {
    const reads: FileReader[] = [];
    vi.spyOn(FileReader.prototype, 'readAsText').mockImplementation(function (this: FileReader) { reads.push(this); });
    const abort = vi.spyOn(FileReader.prototype, 'abort').mockImplementation(() => {});
    const finish = (i: number, text: string) => act(() => {
      Object.defineProperty(reads[i], 'result', { value: text, configurable: true });
      reads[i].onload?.({} as ProgressEvent<FileReader>);
    });
    const fail = (i: number) => act(() => { reads[i].onerror?.({} as ProgressEvent<FileReader>); });
    return { finish, fail, abort };
  }

  it('of an earlier file never replaces the file chosen after it', async () => {
    const user = userEvent.setup();
    const reads = slowReads();
    render(<RestoreNames />);
    await user.upload(chooser(), file('a', 'a.txt'));
    await user.upload(chooser(), file('b', 'b.txt'));
    expect(reads.abort).toHaveBeenCalled();
    reads.finish(1, '[Student] = Mei Li');
    await user.click(answerBox());
    await user.paste('[Student] read.');
    reads.finish(0, '[Student] = Kim Vo');
    reads.fail(0);
    expect(await putBack(user)).toBe('Mei Li read.');
  });

  it('does not bring a key back after "Start again"', async () => {
    const user = userEvent.setup();
    const reads = slowReads();
    render(<RestoreNames />);
    await user.upload(chooser(), file('a', 'a.txt'));
    await user.click(screen.getByRole('button', { name: /start again/i }));
    reads.finish(0, '[Student] = Kim Vo');
    expect(screen.queryByText(/name key loaded/i)).not.toBeInTheDocument();
    reads.fail(0);
    expect(screen.queryByText(/could not be read/i)).not.toBeInTheDocument();
  });

  it('does not replace a key pasted while it was going', async () => {
    const user = userEvent.setup();
    const reads = slowReads();
    render(<RestoreNames />);
    await user.upload(chooser(), file('a', 'a.txt'));
    await user.click(screen.getByRole('textbox', { name: /or paste the name key/i }));
    await user.paste('[Student] = Mei Li');
    await user.click(screen.getByRole('button', { name: /use this key/i }));
    reads.finish(0, '[Student] = Kim Vo');
    await user.click(answerBox());
    await user.paste('[Student]');
    expect(await putBack(user)).toBe('Mei Li');
  });
});

describe('focus and announcements', () => {
  it('keeps focus and says the key was added, then when it was taken away', async () => {
    const user = userEvent.setup();
    render(<RestoreNames />);
    chooser().focus();
    await user.upload(chooser(), file('[Student] = Mei Li\n[Parent 1] = Grace Young', 'k.txt'));
    await screen.findByText(/name key loaded/i);
    const other = screen.getByRole('button', { name: /use a different key/i });
    expect(other).toHaveFocus();
    expect(announced()).toContain('Key added, with 2 names.');
    await user.click(other);
    expect(chooser()).toHaveFocus();
    expect(announced()).toContain('Key removed.');
  });

  it('includes unread lines in what is said', async () => {
    const user = userEvent.setup();
    render(<RestoreNames />);
    await user.upload(chooser(), file('[Student] = Mei Li\n[Parent 1] =', 'k.txt'));
    await screen.findByText(/name key loaded/i);
    expect(announced()).toContain('Key added, with 1 name. 1 line could not be read.');
  });

  it('does not take focus from someone who has moved on to the answer', async () => {
    const user = userEvent.setup();
    const reads: FileReader[] = [];
    vi.spyOn(FileReader.prototype, 'readAsText').mockImplementation(function (this: FileReader) { reads.push(this); });
    render(<RestoreNames />);
    await user.upload(chooser(), file('a', 'a.txt'));
    await user.click(answerBox());
    act(() => {
      Object.defineProperty(reads[0], 'result', { value: '[Student] = Mei Li' });
      reads[0].onload?.({} as ProgressEvent<FileReader>);
    });
    expect(screen.getByText(/name key loaded/i)).toBeInTheDocument();
    expect(answerBox()).toHaveFocus();
  });

  it('keeps focus when the held key is used', async () => {
    holdSensitive({ key_entries: [{ label: '[Student]', real_name: 'Mei Li' }], ambiguity_notes: [], leftover_name_warnings: [] });
    const user = userEvent.setup();
    render(<RestoreNames />);
    await user.click(screen.getByRole('button', { name: /text you just cleaned/i }));
    expect(screen.getByRole('button', { name: /use a different key/i })).toHaveFocus();
    clearSensitive();
  });
});
