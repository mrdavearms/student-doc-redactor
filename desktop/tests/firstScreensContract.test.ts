import { describe, it, expect } from 'vitest';
import {
  documentReadStates, namedSkipCount, pagesPhrase, skippedGroups,
} from '../src/lib/firstScreensContract';
import { dependencyRows } from '../src/lib/firstDependencies';

describe('first-screen engine fields', () => {
  it('returns safe defaults for today\'s replies and for junk', () => {
    for (const input of [null, undefined, 'x', {}, { skipped_files: 'no', documents: 5 }]) {
      expect(skippedGroups(input)).toEqual({ unsupported: [], subfolders: [], other: [], hiddenCount: 0 });
      expect(documentReadStates(input)).toEqual([]);
    }
  });

  it('groups skipped files, counting system files and keeping unknown reasons', () => {
    const groups = skippedGroups({ skipped_files: [
      { name: 'a.xyz', reason: 'unsupported_type' },
      { name: 'sub', reason: 'subfolder' },
      { name: '.DS_Store', reason: 'hidden_or_lock' },
      { name: 'odd', reason: 'something_new' },
      { reason: 'subfolder' },
    ] });
    expect(groups).toEqual({ unsupported: ['a.xyz'], subfolders: ['sub'], other: ['odd'], hiddenCount: 1 });
    expect(namedSkipCount(groups)).toBe(3);
  });

  const state = (fields: Record<string, unknown>) => {
    const [doc] = documentReadStates({ documents: [{ path: '/a.pdf', filename: 'a.pdf', ...fields }] });
    return [doc.status, doc.pages];
  };

  it('says read only when the engine says so', () => {
    expect(state({ unread_pages: [], not_fully_checked: false })).toEqual(['read', []]);
  });

  it('says unread for listed pages or a flagged document', () => {
    expect(state({ unread_pages: [3], not_fully_checked: false })).toEqual(['unread', [3]]);
    expect(state({ unread_pages: [], not_fully_checked: true })).toEqual(['unread', []]);
    expect(state({ not_fully_checked: true })).toEqual(['unread', []]);
  });

  it('says unknown when a field is absent or malformed, never read', () => {
    for (const fields of [
      {},
      { unread_pages: [] },
      { not_fully_checked: false },
      { unread_pages: null, not_fully_checked: false },
      { unread_pages: '2', not_fully_checked: false },
      { unread_pages: ['2'], not_fully_checked: false },
      { unread_pages: [], not_fully_checked: 'no' },
    ]) {
      expect(state(fields)).toEqual(['unknown', []]);
    }
  });

  it('words page lists', () => {
    expect([[], [2], [2, 5], [1, 2, 5]].map(pagesPhrase))
      .toEqual(['some pages', 'page 2', 'pages 2 and 5', 'pages 1, 2 and 5']);
  });

  it('says nothing about a name finder the reply does not mention', () => {
    const rows = dependencyRows({
      libreoffice_ok: true, libreoffice_message: '', tesseract_ok: false, can_convert_word: true,
    });
    expect(rows.map((r) => [r.id, r.ready])).toEqual([['word', true], ['scans', false]]);
  });
});
