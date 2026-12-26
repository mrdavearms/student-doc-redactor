/** A field that is missing, null or the wrong type is never "fine", and never a crash. */
import { describe, it, expect } from 'vitest';
import { documentVerdict, isConfirmedChecked, runVerdict, scanMessages, unreadMessages } from '../src/lib/finishDocuments';
import { documentsNotChecked, filesNeverOpened, leftOutCount } from '../src/lib/finishNotChecked';
import { pasteVerdict } from '../src/lib/finishVerdict';
import { checkState } from '../src/lib/reviewStatus';
import { conversion, deidDoc, deidResults, detection, redactDoc, redactResults } from './helpers/finishData';

/* eslint-disable @typescript-eslint/no-explicit-any */
const ANY = [undefined, null, 'false', 'true', '', 0, 1, {}, [], [null], [{}]] as unknown[];
const pathways = [['redact', redactDoc, redactResults], ['deidentify', deidDoc, deidResults]] as [string, any, any][];
const SHARED = ['success', 'not_fully_checked', 'unread_pages', 'stale_output_exists', 'earlier_output_exists',
  'verification_failures', 'ocr_warnings', 'document_name', 'output_path'];
const DOC_FIELDS: Record<string, string[]> = {
  redact: [...SHARED, 'items_redacted', 'unmatched_selections', 'name_may_be_in_file_name'],
  deidentify: [...SHARED, 'items_replaced', 'image_warnings', 'leftover_name_warnings'],
};
const RUN_FIELDS: Record<string, string[]> = {
  redact: ['document_results', 'total_documents', 'successfully_redacted', 'verification_failures', 'ocr_warnings', 'cancelled', 'output_folder_holds_originals', 'leftover_unverified_files'],
  deidentify: ['document_results', 'total_documents', 'successfully_deidentified', 'verification_failures', 'ocr_warnings', 'cancelled', 'output_folder_holds_originals'],
};
/** The values that are a proper, harmless answer for a field. */
const fine = (field: string, v: unknown) => {
  if (['unread_pages', 'verification_failures', 'ocr_warnings', 'image_warnings', 'leftover_name_warnings', 'leftover_unverified_files'].includes(field)) {
    return Array.isArray(v) && v.length === 0;
  }
  if (field === 'document_name' || field === 'output_path') return typeof v === 'string' && v !== '';
  if (/^(items|total|successfully)_/.test(field)) return v === 1;
  if (field === 'unmatched_selections') return v === 0;
  return false;
};

describe.each(pathways)('%s results', (name, doc, results) => {
  it('is green to begin with', () => {
    expect(runVerdict(results(), { notLookedAt: 0 }).tone).toBe('success');
  });

  const docCases = DOC_FIELDS[name].flatMap((f) => ANY.filter((v) => !fine(f, v)).map((v) => [f, v] as const));
  it.each(docCases)('document %s = %j is not green and does not crash', (field, value) => {
    const bad = { ...doc(), [field]: value };
    const run = { ...results([doc()]), document_results: [bad] };
    expect(runVerdict(run, { notLookedAt: 0 }).tone).not.toBe('success');
    expect(documentVerdict(bad).tone).not.toBe('success');
    expect(() => {
      documentsNotChecked([bad]); isConfirmedChecked(bad); scanMessages(bad); unreadMessages(bad);
    }).not.toThrow();
  });

  const runCases = RUN_FIELDS[name].flatMap((f) => ANY.filter((v) => !fine(f, v)).map((v) => [f, v] as const));
  it.each(runCases)('run %s = %j is not green and does not crash', (field, value) => {
    expect(runVerdict({ ...results(), [field]: value }, { notLookedAt: 0 }).tone).not.toBe('success');
  });

  it('calls null and undefined "could not confirm", in the same words', () => {
    const said = (over: object) => runVerdict(results([doc(over)]), { notLookedAt: 0 });
    expect(said({ unread_pages: null })).toMatchObject({ tone: 'warning', title: 'Checked, with gaps' });
    expect(said({ unread_pages: null }).detail).toMatch(/cannot confirm every page was read/);
    expect(said({ not_fully_checked: null }).detail).toMatch(/cannot confirm every page was read/);
    expect(said({ stale_output_exists: null }).detail).toMatch(/could not confirm that no older file/);
    expect(said({ stale_output_exists: undefined }).detail).toMatch(/could not confirm that no older file/);
  });

  it('counts scanned pages the run reports, even if no document does', () => {
    expect(runVerdict(results([doc()], { ocr_warnings: [{ filename: 'report.pdf', count: 2 }] }), { notLookedAt: 0 }).tone)
      .toBe('warning');
  });
});

it.each(ANY.filter((v) => v !== 0))('pasted text with an unusable count (%j) is not green', (v) => {
  const ok = { leftovers: 0, possibleNames: 0, replacements: 1 };
  expect(pasteVerdict({ ...ok, leftovers: v as any }).tone).not.toBe('success');
  expect(pasteVerdict({ ...ok, possibleNames: v as any }).tone).not.toBe('success');
  if (v !== 1) expect(pasteVerdict({ ...ok, replacements: v as any }).tone).not.toBe('success');
});

describe('files left out', () => {
  it.each(['password_protected', 'failed_conversions', 'skipped_files'])('is not known when %s is missing', (field) => {
    const c = { ...conversion(), [field]: null } as any;
    expect(() => filesNeverOpened(c, detection())).not.toThrow();
    expect(leftOutCount(c, detection())).toBeNull();
  });
  it('is not known when the failed documents are missing', () => {
    expect(leftOutCount(conversion(), { ...detection(), failed_documents: undefined } as any)).toBeNull();
    expect(leftOutCount(null, detection())).toBeNull();
    expect(leftOutCount(conversion(), detection())).toBe(0);
  });
});

it.each([
  [{ unread_pages: null, not_fully_checked: false }], [{ unread_pages: [], not_fully_checked: null }],
  [{ unread_pages: 'none', not_fully_checked: false }], [{ unread_pages: [], not_fully_checked: 'false' }],
])('the review screen does not call %j complete', (d) => {
  expect(checkState(d as any)).not.toBe('complete');
});
