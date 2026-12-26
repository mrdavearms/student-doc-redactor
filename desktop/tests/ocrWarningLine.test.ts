import { describe, it, expect } from 'vitest';
import { ocrWarningLine } from '../src/lib/ocrWarningLine';

const LOOK = 'Look at the pictures on page 2: words in them that are slanted, upside down, pale or handwritten may have been missed.';

describe('ocrWarningLine', () => {
  it('states the number of items on scanned pages', () => {
    expect(ocrWarningLine('report.pdf', 3)).toBe('report.pdf: 3 items were found on scanned pages.');
    expect(ocrWarningLine('report.pdf', 1)).toBe('report.pdf: 1 item was found on scanned pages.');
  });
  it('never says "0 items" for a scanned-page warning with no item on it', () => {
    expect(ocrWarningLine('report.pdf', 0)).toBe('report.pdf: has scanned pages to check.');
  });
  it('says which pages have pictures to look at', () => {
    expect(ocrWarningLine('report.pdf', 0, [`Something else. ${LOOK}`])).toBe(`report.pdf: ${LOOK}`);
    expect(ocrWarningLine('report.pdf', 2, [LOOK])).toBe(`report.pdf: 2 items were found on scanned pages. ${LOOK}`);
  });
});
