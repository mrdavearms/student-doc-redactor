import type { RedactionResults } from '../types';
import { scanMessages } from './finishDocuments';

/** The panel says this once, under the list. */
const COMMON_WORD_NOTE = /\s*A name that is also an everyday word .*? in lowercase\./g;

/** A line for a document with nothing more to say about it.
 *  `count` is the selected items on scanned pages; it is 0 when the only
 *  warning is the common-word note, and "0 items" would read as all clear. */
export function ocrWarningLine(filename: string, count: number): string {
  if (count === 0) return `${filename}: has scanned pages to check.`;
  return `${filename}: ${count} item${count === 1 ? ' was' : 's were'} found on scanned pages.`;
}

/**
 * The lines of the scanned-pages panel. Each document speaks for itself: two
 * can have the same name ("Report.docx" and "Report.pdf"). The run's own list
 * also names documents whose only warning is about something else, so it
 * counts only where the document itself said nothing.
 */
export function scannedLines(r: RedactionResults): string[] {
  const own = r.document_results.flatMap((d) => {
    const said = scanMessages(d).join(' ').replace(COMMON_WORD_NOTE, '').trim();
    return scanMessages(d).length > 0 ? [`${d.document_name}: ${said || 'has scanned pages to check.'}`] : [];
  });
  const spoke = (name: string) => r.document_results.some(
    (d) => d.document_name === name && d.ocr_warnings?.length > 0);
  return [
    ...own,
    ...r.ocr_warnings.filter((w) => !spoke(w.filename)).map((w) => ocrWarningLine(w.filename, w.count)),
  ];
}
