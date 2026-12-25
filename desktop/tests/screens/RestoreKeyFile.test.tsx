// @vitest-environment jsdom
/** Choosing a key file: late reads. */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import RestoreNames from '../../src/pages/RestoreNames';
import { api } from '../../src/api';
import { useStore } from '../../src/store';

beforeEach(() => {
  vi.spyOn(api, 'discardDetection').mockResolvedValue({ discarded: 0 });
  useStore.getState().reset();
});
afterEach(() => vi.restoreAllMocks());

const chooser = () => screen.getByLabelText(/choose the name key file/i);
const answerBox = () => screen.getByRole('textbox', { name: /the ai’s answer/i });
const file = (text: string, name: string) => new File([text], name, { type: 'text/plain' });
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
