/** What went wrong preparing a file, in words a teacher can act on. */
export interface PreparationProblem {
  plain: string;
  /** The engine's own message, when it says more than `plain`. */
  technical?: string;
}

const PATTERNS: Array<[RegExp, string]> = [
  [/timed out/i, 'It took too long to turn into a PDF, so the app gave up.'],
  [/libreoffice[\s\S]*(install|not found)/i, 'LibreOffice is needed to open Word documents, and the app could not find it.'],
  [/not a word document/i, 'It is not a Word document.'],
  [/conversion failed|error during conversion/i, 'It could not be turned into a PDF. The file may be damaged.'],
];

// Written by the engine for the user, so shown as they are.
const ALREADY_PLAIN = [/^This file is damaged, or is not really a PDF\.$/];

export function preparationProblem(reason: unknown): PreparationProblem {
  const raw = typeof reason === 'string' ? reason.trim() : '';
  if (!raw) return { plain: 'The app could not prepare it.' };
  if (ALREADY_PLAIN.some((re) => re.test(raw))) return { plain: raw };
  const plain = PATTERNS.find(([re]) => re.test(raw))?.[1] ?? 'The app could not prepare it.';
  return { plain, technical: raw };
}
