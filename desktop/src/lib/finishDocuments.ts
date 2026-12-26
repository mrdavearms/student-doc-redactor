/** Turns the engine's per-document results into the facts the screens use. */
import { finishVerdict, type Verdict, type VerdictDocument } from './finishVerdict';
import { tidyDocument, tidyRun, type AnyDocument as Result, type AnyRun, type Tidy } from './finishReply';
import { showFolderHoldsOriginals } from './redactFolderWarning';

const NOT_CHECKED_PREFIX = 'Not fully checked: ';

/** The engine's "could not be read" messages for one document. */
export function unreadMessages(d: Result): string[] {
  return tidyDocument(d).ocr_warnings
    .filter((w) => w.startsWith(NOT_CHECKED_PREFIX))
    .map((w) => w.slice(NOT_CHECKED_PREFIX.length));
}

/** Its other warnings, which are about scanned pages. */
export function scanMessages(d: Result): string[] {
  return tidyDocument(d).ocr_warnings.filter((w) => !w.startsWith(NOT_CHECKED_PREFIX));
}

/**
 * Whether an older, unchecked file is still there under the trusted name.
 * `undefined` = the engine did not say. It always should, on both pathways.
 */
export function staleOutput(d: Result): boolean | undefined {
  if (d.stale_output_exists === true || d.stale_output_warning) return true;
  return d.stale_output_exists === false ? false : undefined;
}

/**
 * Whether another file for a finished document, not made by this run, is in the
 * same folder. It may be an earlier copy or somebody's own file. `undefined` = the engine did not say.
 */
export function earlierOutput(d: Result): boolean | undefined {
  if (d.earlier_output_exists === true || d.earlier_output_name || earlierNames(d).length > 0) return true;
  return d.earlier_output_exists === false ? false : undefined;
}

export function earlierNames(d: Result): string[] {
  const t = tidyDocument(d);
  const names = t.earlier_output_names ?? [];
  return names.length > 0 || !t.earlier_output_name ? names : [t.earlier_output_name];
}

export function earlierWarning(d: Result): string {
  const names = earlierNames(d);
  if (names.length > 1) {
    const list = `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`;
    return `Other files, ${list}, with similar names are also in this folder. This run did not make them, and they may hide less. Send the new file.`;
  }
  return `Another file${names.length ? `, ${names[0]},` : ''} with a similar name is also in this folder. This run did not make it, and it may hide less. Send the new file.`;
}

export function hasStaleOutput(d: Result): boolean {
  return staleOutput(d) === true;
}

export function staleWarning(d: Result): string {
  return d.stale_output_warning
    || 'An older file with this name is still in the folder. This run did not make or check it, so do not send it.';
}

export function isUnchecked(d: Result): boolean {
  return d.not_fully_checked === true || (Array.isArray(d.unread_pages) && d.unread_pages.length > 0);
}

/** True only when the engine said, in so many words, that nothing was missed. */
export function isConfirmedChecked(raw: Result): boolean {
  const d = tidyDocument(raw);
  return d.success && d.not_fully_checked === false && d.unread_pages?.length === 0
    && staleOutput(d) !== undefined && earlierOutput(d) !== undefined && !d.reply_incomplete;
}

export function verdictDocument(raw: Result): VerdictDocument {
  const d: Tidy<Result> = tidyDocument(raw);
  return {
    name: d.document_name,
    success: d.success,
    quarantined: Boolean(d.quarantine_path),
    verificationFailed: d.verification_failures.length > 0,
    notFullyChecked: d.not_fully_checked,
    unreadPages: d.unread_pages,
    itemCount: 'items_redacted' in d ? d.items_redacted : d.items_replaced,
    scanned: scanMessages(d).length > 0,
    possibleNames: 'leftover_name_warnings' in d && d.leftover_name_warnings.length > 0,
    staleOutput: staleOutput(d),
    earlierOutput: d.success ? earlierOutput(d) : false,
    unmatched: ('unmatched_selections' in d && d.unmatched_selections) || 0,
    nameInFileName: d.success && 'name_may_be_in_file_name' in d && d.name_may_be_in_file_name === true,
    incomplete: d.reply_incomplete === true,
  };
}

/** The one verdict for a run's results, on a completion or a cancelled screen. */
export function runVerdict(
  raw: AnyRun,
  { notLookedAt, cancelled }: { notLookedAt: number | null; cancelled?: boolean },
): Verdict {
  const r = tidyRun(raw);
  return finishVerdict({
    documents: r.document_results.map(verdictDocument),
    expectedCount: r.total_documents,
    cleanCount: 'successfully_redacted' in r ? r.successfully_redacted : r.successfully_deidentified,
    cancelled: cancelled ?? r.cancelled,
    notLookedAt,
    scannedPagesReported: r.ocr_warnings.length > 0,
    leftoverFiles: ('leftover_unverified_files' in r && r.leftover_unverified_files?.length) || 0,
    incomplete: r.reply_incomplete === true,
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
    outputHoldsOriginals: false, scannedPagesReported: false, leftoverFiles: 0, incomplete: false,
  });
}
