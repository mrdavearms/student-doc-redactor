import { describe, it, expect } from 'vitest';
import { finishVerdict, pasteVerdict, type VerdictDocument, type VerdictFacts } from '../src/lib/finishVerdict';

const doc = (over: Partial<VerdictDocument> = {}): VerdictDocument => ({
  name: 'report.pdf', success: true, quarantined: false, verificationFailed: false,
  notFullyChecked: false, unreadPages: [], itemCount: 3, scanned: false,
  possibleNames: false, staleOutput: false, earlierOutput: false, incomplete: false,
  unmatched: 0, nameInFileName: false, ...over,
});

const facts = (documents: VerdictDocument[] = [doc()], over: Partial<VerdictFacts> = {}): VerdictFacts => ({
  documents,
  expectedCount: documents.length,
  cleanCount: documents.filter((d) => d.success && d.notFullyChecked === false).length,
  cancelled: false,
  notLookedAt: 0,
  verificationFailureCount: 0,
  outputHoldsOriginals: false,
  scannedPagesReported: false,
  incomplete: false,
  leftoverFiles: 0,
  ...over,
});

describe('finishVerdict: green', () => {
  it('is green only when every document was checked and nothing needs a look', () => {
    expect(finishVerdict(facts([doc(), doc({ name: 'b.pdf' })]))).toEqual({
      tone: 'success', title: 'All 2 documents were checked and are ready', detail: '',
    });
    expect(finishVerdict(facts()).title).toBe('1 document was checked and is ready');
  });
});

describe('finishVerdict: failures come first', () => {
  it.each<[string, Partial<VerdictDocument>]>([
    ['errored', { success: false }],
    ['set aside', { success: false, quarantined: true }],
    ['failed a check', { verificationFailed: true }],
  ])('a document that %s', (_n, over) => {
    const v = finishVerdict(facts([doc(), doc({ name: 'bad.pdf', ...over })], { notLookedAt: 4 }));
    expect(v.tone).toBe('danger');
    expect(v.title).toBe('Do not share these files yet');
    expect(v.detail).toContain('bad.pdf');
  });

  it('an older unchecked file under a trusted name, named first', () => {
    const v = finishVerdict(facts([
      doc({ name: 'x.pdf', success: false }),
      doc({ name: 'old.pdf', staleOutput: true }),
    ]));
    expect(v.tone).toBe('danger');
    expect(v.detail).toMatch(/^An older file that was not checked.*old\.pdf/);
    expect(finishVerdict(facts([doc({ staleOutput: true })])).tone).toBe('danger');
  });

  it('a run-level check failure with no matching document', () => {
    expect(finishVerdict(facts([doc()], { verificationFailureCount: 1 })).tone).toBe('danger');
  });
});

describe('finishVerdict: gaps', () => {
  it.each<[string, VerdictFacts, RegExp]>([
    ['unread pages', facts([doc({ notFullyChecked: true, unreadPages: [2, 3] })]), /report\.pdf: pages 2, 3 could not be read/],
    ['not fully checked', facts([doc({ notFullyChecked: true })]), /not fully checked/],
    ['ticked items not found', facts([doc({ notFullyChecked: true, unmatched: 2 })]), /2 ticked items could not be found in report\.pdf/],
    ['no not_fully_checked field', facts([doc({ notFullyChecked: undefined })]), /cannot confirm/],
    ['no unread_pages field', facts([doc({ unreadPages: undefined })]), /cannot confirm/],
    ['files not looked at', facts([doc()], { notLookedAt: 2 }), /2 files were not looked at/],
    ['unknown file list', facts([doc()], { notLookedAt: null }), /does not know/],
    ['no answer about older files', facts([doc({ staleOutput: undefined })]), /could not confirm that no older file/],
    ['a document with no result', facts([doc()], { expectedCount: 2 }), /1 document has no result/],
    ['a stopped run', facts([doc()], { cancelled: true }), /stopped early/],
    ['a count that does not agree', facts([doc()], { cleanCount: 0 }), /counts/],
    ['no count at all', facts([doc()], { cleanCount: undefined }), /counts/],
  ])('%s is amber', (_n, input, detail) => {
    const v = finishVerdict(input);
    expect(v.tone).toBe('warning');
    expect(v.title).toBe('Checked, with gaps');
    expect(v.detail).toMatch(detail);
  });

  it('starts the sentence with a capital, but never changes a file name', () => {
    expect(finishVerdict(facts([doc()], { outputHoldsOriginals: true })).detail).toMatch(/^The output folder/);
    expect(finishVerdict(facts([doc({ notFullyChecked: true })])).detail).toMatch(/^report\.pdf/);
  });

  it('names a few documents and counts the rest', () => {
    const many = Array.from({ length: 6 }, (_, i) => doc({ name: `d${i}.pdf`, notFullyChecked: true }));
    expect(finishVerdict(facts(many)).detail).toMatch(/d0\.pdf.*d2\.pdf.*and 3 more/);
  });
});

describe('finishVerdict: things to look at', () => {
  it.each<[string, VerdictFacts]>([
    ['a possible name', facts([doc({ possibleNames: true })])],
    ['nothing removed', facts([doc({ itemCount: 0 })])],
    ['scanned pages', facts([doc({ scanned: true })])],
    ['originals in the output folder', facts([doc()], { outputHoldsOriginals: true })],
    ['no documents', facts([])],
  ])('%s is never green', (_n, input) => {
    const v = finishVerdict(input);
    expect(v.tone).toBe('warning');
    expect(v.title).toBe('Checked, but look before you share');
  });
});

describe('pasteVerdict', () => {
  const ok = { leftovers: 0, possibleNames: 0, replacements: 2 };
  it('is green only with nothing left over', () => {
    expect(pasteVerdict(ok).tone).toBe('success');
    expect(pasteVerdict({ ...ok, leftovers: 1 })).toMatchObject({ tone: 'danger', title: 'Do not share this text yet' });
    expect(pasteVerdict({ ...ok, possibleNames: 1 }).tone).toBe('warning');
    expect(pasteVerdict({ ...ok, possibleNames: null }).tone).toBe('warning');
    expect(pasteVerdict({ ...ok, replacements: 0 }).tone).toBe('warning');
    expect(pasteVerdict({ ...ok, checkByEye: true }).tone).toBe('warning');
  });
});
