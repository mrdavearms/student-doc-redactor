import { describe, it, expect } from 'vitest';
import { ocrWarningLine, scannedLines } from '../src/lib/ocrWarningLine';
import { redactDoc, redactResults } from './helpers/finishData';

const LOOK = 'Look at the pictures on page 2: words in them that are slanted, upside down, pale or handwritten may have been missed.';

describe('ocrWarningLine', () => {
  it('states the number of items on scanned pages', () => {
    expect(ocrWarningLine('report.pdf', 3)).toBe('report.pdf: 3 items were found on scanned pages.');
    expect(ocrWarningLine('report.pdf', 1)).toBe('report.pdf: 1 item was found on scanned pages.');
  });
  it('never says "0 items" for a scanned-page warning with no item on it', () => {
    expect(ocrWarningLine('report.pdf', 0)).toBe('report.pdf: has scanned pages to check.');
  });
});

it('says which pages have pictures to look at, and the everyday-word note only once', () => {
  const note = 'A name that is also an everyday word is only removed where the scan shows it with a capital letter. Check the scanned pages for one the scan read in lowercase.';
  const r = redactResults([redactDoc({ ocr_warnings: [`2 items were found on scanned pages. ${note} ${LOOK}`] })],
    { ocr_warnings: [{ filename: 'report.pdf', count: 2 }] });
  expect(scannedLines(r)).toEqual([`report.pdf: 2 items were found on scanned pages. ${LOOK}`]);
});
