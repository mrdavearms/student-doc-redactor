/** Turns the engine's per-document results into the facts the screens use. */
import type { DeidentifyDocumentResult, DocumentResult } from '../types';
import type { VerdictDocument } from './finishVerdict';

type Result = DocumentResult | DeidentifyDocumentResult;

const NOT_CHECKED_PREFIX = 'Not fully checked: ';

/** The engine's "could not be read" messages for one document. */
export function unreadMessages(d: Result): string[] {
  return d.ocr_warnings
    .filter((w) => w.startsWith(NOT_CHECKED_PREFIX))
    .map((w) => w.slice(NOT_CHECKED_PREFIX.length));
}

/** Its other warnings, which are about scanned pages. */
export function scanMessages(d: Result): string[] {
  return d.ocr_warnings.filter((w) => !w.startsWith(NOT_CHECKED_PREFIX));
}

/** Read defensively: the field may arrive from a newer engine. */
export function hasStaleOutput(d: Result): boolean {
  return (d as { stale_output_exists?: boolean }).stale_output_exists === true;
}

export function isUnchecked(d: Result): boolean {
  return d.not_fully_checked === true || (d.unread_pages?.length ?? 0) > 0;
}

/** True only when the engine said, in so many words, that nothing was missed. */
export function isConfirmedChecked(d: Result): boolean {
  return d.success && d.not_fully_checked === false && d.unread_pages?.length === 0;
}

export function verdictDocument(d: Result): VerdictDocument {
  return {
    name: d.document_name,
    success: d.success,
    quarantined: Boolean(d.quarantine_path),
    verificationFailed: d.verification_failures.length > 0,
    notFullyChecked: d.not_fully_checked,
    unreadPages: d.unread_pages,
    itemCount: 'items_redacted' in d ? d.items_redacted : d.items_replaced,
    scanned: scanMessages(d).length > 0,
    possibleNames: 'leftover_name_warnings' in d && (d.leftover_name_warnings?.length ?? 0) > 0,
    staleOutput: hasStaleOutput(d),
  };
}
