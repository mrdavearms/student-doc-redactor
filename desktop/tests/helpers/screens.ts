// Shared synthetic data for the first-screen tests.
import type { ConversionResults, DependencyStatus, DetectionResults } from '../../src/types';

export const deps = (over: Partial<DependencyStatus> = {}): DependencyStatus => ({
  libreoffice_ok: true,
  libreoffice_message: 'LibreOffice installed',
  tesseract_ok: true,
  can_convert_word: true,
  ner_ok: true,
  ner_message: 'loaded',
  ...over,
});

export const conversion = (over: Record<string, unknown> = {}): ConversionResults => ({
  pdf_files: ['/synthetic/docs/report.pdf'],
  converted_files: [],
  failed_conversions: [],
  password_protected: [],
  total_files: 1,
  processable_count: 1,
  flagged_count: 0,
  ...over,
});

export const detection = (
  docs: Record<string, unknown>[] = [{}],
  failed: DetectionResults['failed_documents'] = [],
): DetectionResults => ({
  documents: docs.map((d, i) => ({
    path: `/synthetic/docs/report-${i}.pdf`,
    filename: `report-${i}.pdf`,
    matches: [],
    ocr_pages: [],
    // The engine saying it read every page. Set to undefined to leave it out.
    unread_pages: [],
    not_fully_checked: false,
    ...d,
  })),
  total_matches: 0,
  failed_documents: failed,
});
