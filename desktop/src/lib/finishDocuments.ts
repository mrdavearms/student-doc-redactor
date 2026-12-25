/** Turns the engine's per-document results into the facts the screens use. */
import type {
  DeidentifyDocumentResult, DeidentifyResults, DocumentResult, RedactionResults,
} from '../types';
import { finishVerdict, type Verdict, type VerdictDocument } from './finishVerdict';
import { showFolderHoldsOriginals } from './redactFolderWarning';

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

interface StaleFields {
  stale_output_exists?: boolean;
  stale_output_warning?: string | null;
}

/**
 * Whether an older, unchecked file is still there under the trusted name.
 * `undefined` = not known. The redaction engine always says, so silence there is
 * unknown. The de-identify engine does not send this yet: silence there is "not
 * reported", and the field is honoured as soon as it arrives.
 */
export function staleOutput(d: Result): boolean | undefined {
  const r = d as StaleFields;
  if (r.stale_output_exists === true || r.stale_output_warning) return true;
  if (r.stale_output_exists === false) return false;
  return 'items_redacted' in d ? undefined : false;
}

export function hasStaleOutput(d: Result): boolean {
  return staleOutput(d) === true;
}

export function staleWarning(d: Result): string {
  return (d as StaleFields).stale_output_warning
    || 'An older file with this name is still in the folder. This run did not make or check it, so do not send it.';
}

export function isUnchecked(d: Result): boolean {
  return d.not_fully_checked === true || (d.unread_pages?.length ?? 0) > 0;
}

/** True only when the engine said, in so many words, that nothing was missed. */
export function isConfirmedChecked(d: Result): boolean {
  return d.success && d.not_fully_checked === false && d.unread_pages?.length === 0
    && staleOutput(d) !== undefined;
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
    staleOutput: staleOutput(d),
  };
}

/** The one verdict for a run's results, on a completion or a cancelled screen. */
export function runVerdict(
  r: RedactionResults | DeidentifyResults,
  { notLookedAt, cancelled = r.cancelled }: { notLookedAt: number | null; cancelled?: boolean },
): Verdict {
  return finishVerdict({
    documents: r.document_results.map(verdictDocument),
    expectedCount: r.total_documents,
    cleanCount: 'successfully_redacted' in r ? r.successfully_redacted : r.successfully_deidentified,
    cancelled,
    notLookedAt,
    verificationFailureCount: r.verification_failures.length,
    outputHoldsOriginals: showFolderHoldsOriginals(r.output_folder_holds_originals),
  });
}

/** The same judgement for one written file on its own. */
export function documentVerdict(d: Result): Verdict {
  return finishVerdict({
    documents: [verdictDocument(d)],
    expectedCount: 1,
    cleanCount: d.success && d.not_fully_checked === false ? 1 : 0,
    cancelled: false,
    notLookedAt: 0,
    verificationFailureCount: 0,
    outputHoldsOriginals: false,
  });
}
