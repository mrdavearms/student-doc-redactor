import { describe, it, expect, vi, afterEach } from 'vitest';
import { filesNeverOpened, documentsNotChecked } from '../src/lib/finishNotChecked';
import { whileRunInProgress } from '../src/lib/finishRun';
import { friendlyError } from '../src/lib/errorMessage';
import { RunInProgressError } from '../src/api';
import { staleOutput } from '../src/lib/finishDocuments';
import { conversion, deidDoc, redactDoc } from './helpers/finishData';

afterEach(() => vi.unstubAllGlobals());

describe('filesNeverOpened', () => {
  it('lists what was left out, but not the app’s own files or hidden ones', () => {
    const list = filesNeverOpened(conversion({
      password_protected: ['/s/locked.pdf'],
      failed_conversions: [{ path: '/s/broken.docx', reason: 'x' }],
      skipped_files: [
        { name: '.DS_Store', reason: 'hidden_or_lock' },
        { name: '~$notes.docx', reason: 'hidden_or_lock' },
        { name: 'redacted', reason: 'subfolder' },
        { name: 'deidentified_2', reason: 'subfolder' },
        { name: 'redaction_log.txt', reason: 'unsupported_type' },
        { name: 'DO-NOT-UPLOAD-name-key 2026-12-25 101010.txt', reason: 'unsupported_type' },
        { name: 'Term 3', reason: 'subfolder' },
        { name: 'photo.jpg', reason: 'unsupported_type' },
      ],
    }), {
      documents: [], total_matches: 0,
      failed_documents: [{ path: '/s/odd.pdf', filename: 'odd.pdf', reason: 'cannot open PDF' }],
    });
    expect(list.map((f) => f.name)).toEqual(['locked.pdf', 'broken.docx', 'odd.pdf', 'Term 3', 'photo.jpg']);
    expect(list.every((f) => f.reason && f.action)).toBe(true);
  });
});

describe('documentsNotChecked', () => {
  it('lists failed, set-aside and unread documents, and only those', () => {
    const list = documentsNotChecked([
      redactDoc(),
      redactDoc({ document_name: 'u.pdf', not_fully_checked: true, unread_pages: [4] }),
      redactDoc({ document_name: 'q.pdf', success: false, quarantine_path: '/o/q.UNVERIFIED.pdf', verification_failures: ['found'] }),
      redactDoc({ document_name: 'e.pdf', success: false, error_message: 'Redaction failed: boom' }),
    ]);
    expect(list.map((f) => f.name)).toEqual(['u.pdf', 'q.pdf', 'e.pdf']);
    expect(list[0].reason).toBe('Page 4 could not be read in full.');
    expect(list[1].reason).toContain('set aside');
  });
});

describe('whileRunInProgress', () => {
  it('turns the flag off after success and after an error', async () => {
    const set = vi.fn(() => Promise.resolve());
    vi.stubGlobal('window', { electronAPI: { setRunInProgress: set } });
    await whileRunInProgress(async () => 1);
    await expect(whileRunInProgress(async () => { throw new Error('no'); })).rejects.toThrow('no');
    expect(set.mock.calls).toEqual([[true], [false], [true], [false]]);
  });

  it('works without the desktop shell', async () => {
    await expect(whileRunInProgress(async () => 'ok')).resolves.toBe('ok');
  });
});

describe('new engine messages', () => {
  it('words a busy engine, a refused folder and an unwritable key folder', () => {
    expect(friendlyError(new RunInProgressError())).toBe(
      'The app is still finishing the last run. Wait for it to finish, then try again.');
    expect(friendlyError(new Error('That folder is not part of this session.'))).toContain('only open folders');
    expect(friendlyError(new Error('Saving failed: the name key cannot be written to /x. Permission denied')))
      .toContain("Couldn't save the file");
  });
});

describe('staleOutput', () => {
  it('treats silence from the redaction engine as unknown', () => {
    expect(staleOutput(redactDoc())).toBe(false);
    expect(staleOutput(redactDoc({ stale_output_exists: undefined, stale_output_warning: undefined }))).toBeUndefined();
    expect(staleOutput(redactDoc({ stale_output_exists: true }))).toBe(true);
  });

  it('treats silence from the de-identify engine as unknown too, and honours the field', () => {
    expect(staleOutput(deidDoc())).toBe(false);
    expect(staleOutput(deidDoc({ stale_output_exists: undefined, stale_output_warning: undefined }))).toBeUndefined();
    expect(staleOutput({ ...deidDoc(), stale_output_exists: true } as never)).toBe(true);
    expect(staleOutput({ ...deidDoc(), stale_output_warning: 'Old file left.' } as never)).toBe(true);
  });
});
