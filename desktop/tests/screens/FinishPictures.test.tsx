// @vitest-environment jsdom
/** What the finish screens say about pictures, scans and gaps (final review). */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import DocumentCard from '../../src/components/DocumentCard';
import { deidentifyShareItems, redactShareItems } from '../../src/components/finishShareItems';
import { runVerdict } from '../../src/lib/finishDocuments';
import type { DeidentifyResults, RedactionResults } from '../../src/types';
import { deidDoc, deidResults, redactDoc, redactResults } from '../helpers/finishData';

const look = (pages: string) => `Look at the pictures on ${pages}: words in them that are slanted may have been missed.`;
const SPELT = 'Not fully checked: a selected name may still be readable on page 2.';
const items = (r: RedactionResults) => redactShareItems(r, { selectedCommonWord: false, neverOpened: 0 });
const deidItems = (r: DeidentifyResults) => deidentifyShareItems(r, { neverOpened: 0, needsReview: true });
const shown = (list: ReturnType<typeof items>, id: string) => {
  cleanup();
  render(<div data-testid="item">{list.find((i) => i.id === id)?.children}</div>);
  return screen.getByTestId('item');
};

beforeEach(() => vi.restoreAllMocks());
afterEach(cleanup);

it('gives each document its own pages when two share a name', () => {
  const r = redactResults([
    redactDoc({ document_name: 'Report.pdf', ocr_warnings: [look('page 1')] }),
    redactDoc({ document_name: 'Report.pdf', ocr_warnings: [look('pages 4, 7')] }),
  ], { ocr_warnings: [{ filename: 'Report.pdf', count: 0 }, { filename: 'Report.pdf', count: 0 }] });
  const text = shown(items(r), 'scanned');
  expect(text).toHaveTextContent('on page 1');
  expect(text).toHaveTextContent('on pages 4, 7');
});

it('does not report scans in a document that has none', () => {
  const r = redactResults([redactDoc({ document_name: 'typed.pdf', not_fully_checked: true, ocr_warnings: [SPELT] })],
    { ocr_warnings: [{ filename: 'typed.pdf', count: 0 }] });
  expect(items(r).map((i) => i.id)).not.toContain('scanned');
  expect(items(r).find((i) => i.id === 'unread')?.title).toBe('Some documents were not fully checked');
});

it('says pages could not be read only when pages could not be read', () => {
  const title = (d: object) => deidItems(deidResults([deidDoc({ not_fully_checked: true, ...d })])).find((i) => i.id === 'unread')?.title;
  expect(title({ ocr_warnings: [SPELT] })).toBe('Some documents were not fully checked');
  expect(title({ unread_pages: [2] })).toBe('Some pages could not be read in full');
});

it('calls a picture a picture, on the verdict and on the card', async () => {
  const doc = redactDoc({ document_name: 'typed.pdf', ocr_warnings: [look('page 2')] });
  expect(runVerdict(redactResults([doc]), { notLookedAt: 0 }).detail).toMatch(/pictures and scanned pages in typed\.pdf/);
  render(<DocumentCard result={doc} categoryCounts={{}} hasMediumConfidence={false} />);
  await userEvent.click(screen.getByRole('button'));
  expect(screen.getByText(look('page 2'))).toBeInTheDocument();
  expect(screen.queryByText(/It has scanned pages/)).not.toBeInTheDocument();
});

it('says so when the de-identify log was not saved', () => {
  expect(deidItems(deidResults([deidDoc()], { log_path: null })).map((i) => i.id)).toContain('log');
  expect(deidItems(deidResults([deidDoc()], { log_path: '/s/x.txt' })).map((i) => i.id)).not.toContain('log');
});

it('does not say a file was set aside when it could not be', () => {
  const r = redactResults([redactDoc({
    document_name: 'q.pdf', success: false, output_path: null, quarantine_path: null, verification_failures: ['Page 1: x'],
    error_message: 'This document could not be verified, and the unverified copy could not be set aside: locked',
  })], { verification_failures: [{ filename: 'q.pdf', message: 'Page 1: x' }] });
  expect(shown(items(r), 'verification')).not.toHaveTextContent('is set aside with UNVERIFIED');
  expect(shown(items(r), 'verification')).toHaveTextContent('No copy was kept of q.pdf');
});
