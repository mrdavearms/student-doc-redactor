import { describe, it, expect } from 'vitest';
import {
  namedSkipCount, pagesPhrase, skippedGroups, uncheckedDocuments,
} from '../src/lib/firstScreensContract';
import { dependencyRows } from '../src/lib/firstDependencies';

describe('first-screen engine fields', () => {
  it('returns safe defaults for today\'s replies and for junk', () => {
    for (const input of [null, undefined, 'x', {}, { skipped_files: 'no', documents: 5 }]) {
      expect(skippedGroups(input)).toEqual({ unsupported: [], subfolders: [], other: [], hiddenCount: 0 });
      expect(uncheckedDocuments(input)).toEqual([]);
    }
    expect(uncheckedDocuments({ documents: [{ path: '/a.pdf', filename: 'a.pdf' }] })).toEqual([]);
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

  it('finds documents with unread pages or flagged as not fully checked', () => {
    expect(uncheckedDocuments({ documents: [
      { path: '/a.pdf', filename: 'a.pdf', unread_pages: [3] },
      { path: '/b.pdf', filename: 'b.pdf', not_fully_checked: true },
      { path: '/c.pdf', filename: 'c.pdf', unread_pages: [] },
    ] }).map((d) => [d.filename, d.pages])).toEqual([['a.pdf', [3]], ['b.pdf', []]]);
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
