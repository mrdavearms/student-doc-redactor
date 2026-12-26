import { BackendUnreachableError } from '../api';
import { recordRawError, sanitiseForReport } from './faultReport';

const CHECKER_COULD_NOT_RUN =
  'The text checker could not run on this computer, so this file could not be confirmed clean. Open it and check by eye.';

const PATTERNS: Array<[RegExp, string]> = [
  // Must precede the generic patterns below: the raw text is a dyld/DLL load
  // error full of file paths, and it means the checker never ran, not that it
  // found anything.
  [/OCR verification error[\s\S]*(dyld|librar|\.dylib|\.dll|tesseract is not installed)/i, CHECKER_COULD_NOT_RUN],
  [/run_in_progress/i, 'The app is still finishing the last run. Wait for it to finish, then try again.'],
  [/not part of this session/i,
    "The app can only open folders it has used since it started. Open the folder yourself from Finder or File Explorer."],
  [/preview not available/i, "That page can't be previewed here. Open the file from its folder instead."],
  [/has not been prepared/i, "Those documents need to be prepared again. Please wait a moment, then press Continue."],
  [/folder not found/i, "That folder couldn't be found. Check the path and try again."],
  [/file not found/i, "That file couldn't be opened. It may have been moved, renamed, or deleted."],
  [/no cached detection data/i, "The detection step needs to run again. Please go back one step and try again."],
  [/newer scan has already started/i, "Another scan started after this one, so these results couldn't be used. Please try again."],
  [/newer preparation has started/i, "The files were prepared again while this was going, so these results couldn't be used. Please try again."],
  [/cannot open pdf/i, "One of the PDFs couldn't be read. It may be corrupted or password-protected."],
  [/manual pii text must be at least \d characters/i, "That's too short to redact reliably — please enter at least 2 characters."],
  [/does not exist in this document/i, "That document doesn't have that many pages. Check the page number and try again."],
  [/page \d+ out of range/i, "Couldn't load that page from the PDF."],
  [/no text was provided/i, "Paste some text before continuing."],
  [/over the [\d,]+ limit/i, "That's more text than this screen handles. Save it as a document and use the document pathway instead."],
  [/character that can't be read properly/i, "That text has a character that can't be read properly — this can happen with text copied from certain sources. Try copying it again, or paste a different section."],
  [/cleaning text failed/i, "Something went wrong while cleaning your text. Please try again."],
  [/unsupported file type/i, "That can only be saved as a PDF or a text file."],
  [/saving failed/i, "Couldn't save the file. Check you have permission to write to that folder and try again."],
  [/detection failed/i, "Something went wrong while detecting personal information. Please try that step again."],
  [/folder processing failed/i, "Something went wrong while processing that folder. Please try again."],
  [/file processing failed/i, "Something went wrong while preparing that document. Please try again."],
  [/redaction failed/i, "Something went wrong while redacting the documents. Please try again."],
  [/de-identification failed/i, "Something went wrong while de-identifying the documents. Please try again."],
  [/reading people failed/i, "Something went wrong while working out who's who. Please go back one step and try again."],
  [/label preview failed/i, "Couldn't preview the labels — your choices are still saved."],
  [/no extracted text available/i, "That document's text couldn't be read. Please go back one step and try again."],
  // DetectionService.failed_documents — the document was skipped, not the run.
  [/error extracting text from pdf/i, "This file couldn't be opened as a PDF. It may be damaged or password-protected."],
  [/api token/i, "The app couldn't authenticate with its redaction engine. Please restart the app."],
  [/permission denied|errno 13|winerror 32|being used by another process/i,
    "The file couldn't be written — it may be open in another program (like Adobe Reader or Word). Close it there and try again."],
  [/too large to preview/i, "This file is too large to preview in the app — open it from the output folder instead."],
  [/outside the output folder|not a de-identified output file/i,
    "That file can't be opened from here. Use the output folder instead."],
];

const FALLBACK = "Something went wrong. Please try again, or restart the app if this keeps happening.";
const BACKEND_DOWN = "The redaction engine isn't responding. Please restart the app.";

/**
 * Per-document error text (shown on completion cards). Service-authored
 * messages are already teacher-friendly, so unmatched strings pass through
 * with paths stripped — unlike friendlyError, which falls back to a generic.
 */
export function friendlyDocumentError(raw: string | null): string {
  if (!raw) return 'Processing did not complete.';
  for (const [re, msg] of PATTERNS) {
    if (re.test(raw)) return msg;
  }
  return sanitiseForReport(raw);
}

/**
 * True when a verification failure means the checker itself failed (e.g.
 * Tesseract would not load), as opposed to it finding text still visible.
 * The completion screens word their warning differently for the two.
 */
export function verificationCouldNotRun(message: string): boolean {
  return /OCR verification error/i.test(message);
}

export function friendlyError(err: unknown): string {
  if (err instanceof BackendUnreachableError) {
    recordRawError('Backend not reachable');
    return BACKEND_DOWN;
  }
  const raw = err instanceof Error ? err.message : String(err);
  // Recorded for the "Report this problem" email — sanitised before use.
  recordRawError(raw);
  for (const [re, msg] of PATTERNS) {
    if (re.test(raw)) return msg;
  }
  return FALLBACK;
}
