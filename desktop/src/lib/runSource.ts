/**
 * Which source and names a stored result was made from. Results outlive the
 * screens that made them, so each one is stamped when its request STARTS and
 * ignored once the stamp no longer matches what the user has chosen.
 */
import type { ConversionResults, DetectionResults, InputMode } from '../types';
import { digest } from './digest';

export interface RunInputs {
  inputMode: InputMode;
  filePath: string;
  folderPath: string;
  pastedText: string;
  studentName: string;
  parentNames: string;
  familyNames: string;
  organisationNames: string;
}

interface Provenance extends RunInputs {
  conversionResults: ConversionResults | null;
  conversionFolderPath: string;
  conversionRun: number;
  detectionResults: DetectionResults | null;
  detectionMadeFor: string;
}

export const splitNames = (names: string): string[] =>
  names.split(',').map((n) => n.trim()).filter(Boolean);

/** The single file or the folder. Empty for pasted text, which has no path. */
export function sourcePath(s: RunInputs): string {
  return s.inputMode === 'file' ? s.filePath : s.inputMode === 'folder' ? s.folderPath : '';
}

/** What is being worked on. Pasted text goes in as a digest, never a copy. */
export function sourceKey(s: RunInputs): string {
  return JSON.stringify([s.inputMode, s.inputMode === 'paste' ? digest(s.pastedText) : sourcePath(s)]);
}

/**
 * Source, names, and which preparation of the files. The last one matters
 * because the same folder can hold different files the next time it is read.
 */
export function detectionKey(s: RunInputs & Pick<Provenance, 'conversionRun'>): string {
  return JSON.stringify([
    sourceKey(s),
    s.inputMode === 'paste' ? 0 : s.conversionRun,
    s.studentName.trim(),
    splitNames(s.parentNames), splitNames(s.familyNames), splitNames(s.organisationNames),
  ]);
}

export function conversionIsCurrent(s: Provenance): boolean {
  return s.conversionResults !== null && s.conversionFolderPath === sourcePath(s);
}

/** True only when the findings in hand were made for exactly these choices. */
export function detectionIsCurrent(s: Provenance): boolean {
  return s.detectionResults !== null && s.detectionMadeFor === detectionKey(s);
}
