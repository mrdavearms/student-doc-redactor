/** Made-up results for the finish-screen tests. */
import type {
  ConversionResults, DeidentifyDocumentResult, DeidentifyResults, DetectionResults,
  DocumentResult, RedactionResults,
} from '../../src/types';

export const conversion = (over: Partial<ConversionResults> = {}): ConversionResults => ({
  pdf_files: [], converted_files: [], failed_conversions: [], password_protected: [],
  skipped_files: [], total_files: 1, processable_count: 1, flagged_count: 0, ...over,
});

export const detection = (names = ['report.pdf'], over: Partial<DetectionResults> = {}): DetectionResults => ({
  documents: names.map((filename) => ({
    path: `/s/${filename}`, filename, ocr_pages: [], unread_pages: [], not_fully_checked: false,
    matches: [{
      text: 'Mei Li', category: 'Student name', confidence: 1, confidence_label: 'high',
      page_num: 1, line_num: 1, context: 'Mei Li', source: 'regex', bbox: null,
    }],
  })),
  total_matches: names.length,
  failed_documents: [],
  ...over,
});

export const redactDoc = (over: Partial<DocumentResult> = {}): DocumentResult => {
  const name = over.document_name ?? 'report.pdf';
  return {
    document_name: name, source_path: `/s/${name}`, output_path: `/s/redacted/${name}`,
    success: true, items_redacted: 2, verification_failures: [], ocr_warnings: [],
    error_message: null, quarantine_path: null, not_fully_checked: false, unread_pages: [],
    stale_output_exists: false, stale_output_warning: null,
    earlier_output_exists: false, earlier_output_name: null, earlier_output_names: [],
    unmatched_selections: 0, name_may_be_in_file_name: false, output_name_note: null, ...over,
  };
};

export const redactResults = (
  docs: DocumentResult[] = [redactDoc()], over: Partial<RedactionResults> = {},
): RedactionResults => ({
  redacted_folder: '/s/redacted', document_results: docs, log_content: 'log', log_path: '/s/redaction_log.txt',
  total_documents: docs.length,
  successfully_redacted: docs.filter((d) => d.success && !d.not_fully_checked).length,
  verification_failures: docs.flatMap((d) =>
    d.verification_failures.map((message) => ({ filename: d.document_name, message }))),
  ocr_warnings: [], cancelled: false, output_folder_holds_originals: false,
  log_warning: null, leftover_unverified_files: [], ...over,
});

export const deidDoc = (over: Partial<DeidentifyDocumentResult> = {}): DeidentifyDocumentResult => {
  const name = over.document_name ?? 'report.pdf';
  return {
    document_name: name, output_path: `/s/deidentified/${name}_deidentified.txt`, success: true,
    items_replaced: 2, verification_failures: [], ocr_warnings: [], image_warnings: [],
    leftover_name_warnings: [], error_message: null, quarantine_path: null,
    not_fully_checked: false, unread_pages: [], stale_output_exists: false, stale_output_warning: null,
    earlier_output_exists: false, earlier_output_name: null, earlier_output_names: [], ...over,
  };
};

export const deidResults = (
  docs: DeidentifyDocumentResult[] = [deidDoc()], over: Partial<DeidentifyResults> = {},
): DeidentifyResults => ({
  output_folder: '/s/deidentified',
  key_file_path: '/s/DO-NOT-UPLOAD-name-key 2026-12-25 101010.txt',
  key_file_name: 'DO-NOT-UPLOAD-name-key 2026-12-25 101010.txt',
  output_folder_holds_originals: false, document_results: docs, log_content: 'log', log_path: '/s/deidentification_log.txt',
  total_documents: docs.length,
  successfully_deidentified: docs.filter((d) => d.success && !d.not_fully_checked).length,
  verification_failures: docs.flatMap((d) =>
    d.verification_failures.map((message) => ({ filename: d.document_name, message }))),
  ocr_warnings: [], cancelled: false, ...over,
});
