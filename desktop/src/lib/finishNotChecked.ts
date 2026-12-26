/** The "Files not checked" list: what was missed, why, and what to do. */
import type {
  ConversionResults, DeidentifyDocumentResult, DetectionResults, DocumentResult,
} from '../types';
import { preparationProblem } from './conversionReason';
import { friendlyDocumentError, verificationCouldNotRun } from './errorMessage';
import { pagesText } from './finishVerdict';
import { isUnchecked } from './finishDocuments';
import { tidyDocument } from './finishReply';
import { basename } from './paths';

export interface NotCheckedFile {
  /** Unique within a list (names repeat across a folder). */
  id: string;
  name: string;
  reason: string;
  action: string;
}

// The app's own files and folders, left there by an earlier run. They are not
// documents anyone expected to be checked.
const OWN_FOLDER = /^(redacted|deidentified)(_\d+)?$/i;
const OWN_FILE = /^(redaction_log\.txt|deidentification_log\.txt|DO-NOT-UPLOAD-name-key.*\.txt)$/i;

const items = <T>(v: T[] | null | undefined): T[] => (Array.isArray(v) ? v : []);

/** How many files never reached the run, or `null` when a list is missing. */
export function leftOutCount(
  conversion: ConversionResults | null,
  detection: DetectionResults | null,
): number | null {
  const lists = [
    conversion?.password_protected, conversion?.failed_conversions, conversion?.skipped_files,
    detection?.failed_documents,
  ];
  return lists.every(Array.isArray) ? filesNeverOpened(conversion, detection).length : null;
}

/** Files in the chosen place that never reached the run. */
export function filesNeverOpened(
  conversion: ConversionResults | null,
  detection: DetectionResults | null,
): NotCheckedFile[] {
  const out: NotCheckedFile[] = [];
  for (const path of items(conversion?.password_protected)) {
    out.push({
      id: `pw:${path}`, name: basename(path), reason: 'It has a password.',
      action: 'Remove the password, then run it again.',
    });
  }
  for (const f of items(conversion?.failed_conversions)) {
    out.push({
      id: `conv:${f.path}`, name: basename(f.path), reason: preparationProblem(f.reason).plain,
      action: 'Open it, save it again as a PDF, then run that copy.',
    });
  }
  for (const f of items(detection?.failed_documents)) {
    out.push({
      id: `scan:${f.path}`, name: f.filename, reason: friendlyDocumentError(f.reason),
      action: 'Check that it opens, then run it again.',
    });
  }
  for (const f of items(conversion?.skipped_files)) {
    // Hidden files and Word's lock files are not documents.
    if (f.reason === 'hidden_or_lock') continue;
    if (f.reason === 'subfolder') {
      if (OWN_FOLDER.test(f.name)) continue;
      out.push({
        id: `skip:${f.name}`, name: f.name, reason: 'A folder inside your folder. Nothing in it was looked at.',
        action: 'Run that folder on its own if it holds documents.',
      });
    } else {
      if (OWN_FILE.test(f.name)) continue;
      out.push({
        id: `skip:${f.name}`, name: f.name, reason: 'Not a Word or PDF file.',
        action: 'Save it as a Word or PDF file if it needs checking.',
      });
    }
  }
  return out;
}

/** Documents the run worked on but could not fully vouch for. */
export function documentsNotChecked(
  documents: (DocumentResult | DeidentifyDocumentResult)[],
): NotCheckedFile[] {
  return documents.map(tidyDocument).flatMap((d, i): NotCheckedFile[] => {
    const id = `run:${i}:${d.document_name}`;
    const name = d.document_name;
    if (d.verification_failures.length > 0 || d.quarantine_path) {
      const couldNotRun = d.verification_failures.length > 0
        && d.verification_failures.every(verificationCouldNotRun);
      return [{
        id, name,
        reason: couldNotRun
          ? 'The check could not run, so the copy was set aside.'
          : 'A check found text that may still be visible, so the copy was set aside.',
        action: 'Open the set-aside file and check it by eye before using it.',
      }];
    }
    if (!d.success) {
      return [{
        id, name, reason: friendlyDocumentError(d.error_message),
        action: 'No checked copy was made. Fix the problem, then run it again.',
      }];
    }
    if (isUnchecked(d)) {
      const pages = d.unread_pages ?? [];
      return [{
        id, name,
        reason: pages.length
          ? `${pagesText(pages).replace(/^p/, 'P')} could not be read in full.`
          : 'It was not fully checked.',
        action: 'Read those parts yourself before sharing.',
      }];
    }
    return [];
  });
}
