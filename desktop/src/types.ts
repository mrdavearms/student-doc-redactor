/** Screens in the wizard flow */
export type Screen =
  | 'setup'
  | 'mode_selection'
  | 'folder_selection'
  | 'conversion_status'
  | 'text_scan'
  | 'document_review'
  | 'no_pii_found'
  | 'people_review'
  | 'final_confirmation'
  | 'completion'
  | 'restore_names';

/** What the user picked to clean: one document, a whole folder, or pasted text */
export type InputMode = 'file' | 'folder' | 'paste';

/**
 * Which pathway the user chose at the start:
 *  - 'redact'     — black out PII, producing redacted PDFs
 *  - 'deidentify' — replace PII with labels, producing text safe to paste into AI
 * Everything between step 1 and the review screen is identical; only the final
 * output step differs.
 */
export type WorkflowMode = 'redact' | 'deidentify';

export interface StepInfo { key: Screen; label: string; step: number }

/**
 * The wizard's steps for a given pathway and input.
 *
 * De-identify has one extra step (classifying who each person is), and paste
 * REPLACES the conversion step with a scan step rather than skipping it — a
 * skipped step would need a third auto-advance stamp alongside autoAdvancedKey
 * and peopleAutoSkippedKey, which is exactly the forward-bounce trap those two
 * had to be split apart to avoid.
 */
export function screensFor(
  mode: WorkflowMode,
  inputMode: InputMode = 'folder',
): StepInfo[] {
  const isPaste = inputMode === 'paste';
  const steps: { key: Screen; label: string }[] = [
    { key: 'folder_selection', label: isPaste ? 'Enter Text' : 'Select Documents' },
    isPaste
      ? { key: 'text_scan', label: 'Scan Text' }
      : { key: 'conversion_status', label: 'Convert Docs' },
    { key: 'document_review', label: 'Review findings' },
    ...(mode === 'deidentify'
      ? [{ key: 'people_review' as Screen, label: "Who's Who" }]
      : []),
    { key: 'final_confirmation', label: 'Confirm' },
    { key: 'completion', label: 'Complete' },
  ];
  return steps.map((s, i) => ({ ...s, step: i + 1 }));
}

/** Redact-mode steps. Prefer screensFor(mode) — this is the default pathway. */
export const SCREENS: StepInfo[] = screensFor('redact');

/** API response types */

export interface DependencyStatus {
  libreoffice_ok: boolean;
  libreoffice_message: string;
  tesseract_ok: boolean;
  /** Why not, when `tesseract_ok` is false. */
  tesseract_message?: string;
  can_convert_word: boolean;
  ner_ok?: boolean;
  ner_message?: string;
}

/** An entry in the chosen folder that was not looked at. */
export interface SkippedFile {
  name: string;
  reason: 'unsupported_type' | 'subfolder' | 'hidden_or_lock';
}

/** One entry of pdf_files or converted_files, and the file it came from. */
export interface PreparedDocument {
  path: string;
  /** Of the file in the chosen folder, not of a converted copy. */
  source_size?: number | null;
  /** Nanoseconds, so past what a number holds exactly. Compare it only with
   *  another one that arrived the same way. */
  source_mtime_ns?: number | null;
}

export interface ConversionResults {
  pdf_files: string[];
  converted_files: string[];
  failed_conversions: { path: string; reason: string }[];
  password_protected: string[];
  /** Entries nobody looked at. Not in any of the counts below. */
  skipped_files?: SkippedFile[];
  documents?: PreparedDocument[];
  total_files: number;
  processable_count: number;
  flagged_count: number;
}

export interface PIIMatch {
  text: string;
  category: string;
  confidence: number;
  confidence_label: string;
  page_num: number;
  line_num: number;
  context: string;
  source: string;
  bbox: number[] | null;
  /** A name that is also an ordinary word: matched only when not all lowercase. */
  common_word?: boolean;
  /** Typed in for another document and added to this one as well. */
  added_everywhere?: boolean;
}

export interface DocumentPII {
  path: string;
  filename: string;
  matches: PIIMatch[];
  ocr_pages: number[];
  /** Pages (from 1) holding something nobody could read. */
  unread_pages?: number[];
  /** When true, an empty `matches` does NOT mean the document is clean. */
  not_fully_checked?: boolean;
}

/** A document detection could not read. It is NOT in `documents`. */
export interface FailedDocument {
  path: string;
  filename: string;
  reason: string;
}

export interface DetectionResults {
  documents: DocumentPII[];
  total_matches: number;
  failed_documents: FailedDocument[];
}

export interface DocumentResult {
  document_name: string;
  /** The input path — document_name repeats across a folder (Report.docx → Report.pdf). */
  source_path: string;
  output_path: string | null;
  success: boolean;
  items_redacted: number;
  verification_failures: string[];
  ocr_warnings: string[];
  error_message: string | null;
  quarantine_path: string | null;
  /** Can be true while `success` is true: a verified file was written, but
   *  `unread_pages` were never read. Not a clean result. */
  not_fully_checked?: boolean;
  unread_pages?: number[];
  /** Selected items nothing was removed for. Above 0, `not_fully_checked` is
   *  true as well, and it can be so with no unread page. */
  unmatched_selections?: number;
  /** The output file's own name may still name somebody who was ticked. */
  name_may_be_in_file_name?: boolean;
  /** This document failed, and an older file not made by this run is still
   *  there under a name its copy could have had. The warning names it. */
  stale_output_exists?: boolean;
  stale_output_warning?: string | null;
  /** This document succeeded, and older copies of it, not made by this run,
   *  are in the same folder. `earlier_output_name` is the first of the names. */
  earlier_output_exists?: boolean;
  earlier_output_name?: string | null;
  earlier_output_names?: string[];
  /** Why the copy has another name than expected: a file with that name
   *  appeared in the output folder during the run. */
  output_name_note?: string | null;
}

/** How far the current run has got. `page` is null when it is not known. */
export interface RunProgress {
  running: boolean;
  phase: 'idle' | 'starting' | 'redacting' | 'deidentifying' | 'checking';
  /** From 1; 0 before the first document. */
  document_index: number;
  document_count: number;
  page: number | null;
  page_count: number | null;
}

export interface PreviewResponse {
  image_base64: string;
  total_pages: number;
  page_num: number;
}

export interface RedactionResults {
  redacted_folder: string;
  document_results: DocumentResult[];
  log_content: string;
  log_path: string | null;
  total_documents: number;
  successfully_redacted: number;
  verification_failures: { filename: string; message: string }[];
  ocr_warnings: { filename: string; count: number }[];
  cancelled: boolean;
  output_folder_holds_originals: boolean;
  /** Set when the log could not be saved, so it is only in `log_content`. */
  log_warning?: string | null;
  /** Copies an earlier run left half checked in the output folder. Names may
   *  still be readable in them. */
  leftover_unverified_files?: string[];
}

export interface DeidentifyDocumentResult {
  document_name: string;
  output_path: string | null;
  success: boolean;
  items_replaced: number;
  verification_failures: string[];
  ocr_warnings: string[];
  image_warnings: string[];
  /** Post-run NER sweep: names still readable in the output. Real names —
   *  display only, never persisted. */
  leftover_name_warnings: string[];
  error_message: string | null;
  quarantine_path: string | null;
  /** As on DocumentResult: can be true while `success` is true. */
  not_fully_checked?: boolean;
  unread_pages?: number[];
  /** As on DocumentResult. */
  stale_output_exists?: boolean;
  stale_output_warning?: string | null;
  earlier_output_exists?: boolean;
  earlier_output_name?: string | null;
  earlier_output_names?: string[];
}

export interface PersonInfo {
  full_name: string;
  label: string;
  role: string;
  custom_label: string | null;
  suggested_role: string;
  /** 'likely' | 'possible' | 'unknown' | 'entered' */
  confidence: string;
  evidence: string;
  snippet: string;
  occurrences: number;
  /** 'entered' (typed into the form) | 'detected' */
  source: string;
}

export interface PeopleResponse {
  people: PersonInfo[];
  roles: { key: string; label: string }[];
}

export interface LabelPreviewResponse {
  labels: Record<string, string>;
}

export interface KeyEntry { label: string; real_name: string }

export interface CleanTextResult {
  text: string;
  replacements: number;
  leftovers: string[];
  key_entries: KeyEntry[];
  ambiguity_notes: string[];
  leftover_name_warnings: string[];
  /** A selected name may still stand there with its letters spaced out. */
  check_by_eye: boolean;
}

export interface DeidentifyResults {
  output_folder: string;
  /** Written next to the ORIGINALS — never inside output_folder. */
  key_file_path: string | null;
  /** The key file's name alone. Different for every run. */
  key_file_name?: string | null;
  /** The user pointed output at the folder holding the originals, so that
   *  folder is NOT safe to share wholesale. */
  output_folder_holds_originals: boolean;
  document_results: DeidentifyDocumentResult[];
  log_content: string;
  log_path: string | null;
  total_documents: number;
  successfully_deidentified: number;
  verification_failures: { filename: string; message: string }[];
  ocr_warnings: { filename: string; count: number }[];
  cancelled: boolean;
}
