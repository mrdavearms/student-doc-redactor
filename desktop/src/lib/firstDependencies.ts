/** Plain-language rows for what the dependency check actually reported. */
import type { DependencyStatus } from '../types';

export interface DependencyRow {
  id: 'word' | 'scans' | 'names';
  label: string;
  ready: boolean;
  /** What this means for the teacher. */
  detail: string;
}

export function dependencyRows(deps: DependencyStatus): DependencyRow[] {
  const why = deps.tesseract_message ? ` What the app was told: ${deps.tesseract_message}.` : '';
  const rows: DependencyRow[] = [
    {
      id: 'word',
      label: 'Word converter (LibreOffice)',
      ready: deps.libreoffice_ok,
      detail: deps.libreoffice_ok
        ? 'Word documents can be opened.'
        : 'Word documents cannot be opened until LibreOffice is installed. PDFs still work.',
    },
    {
      id: 'scans',
      label: 'Scanned-page reader',
      ready: deps.tesseract_ok,
      detail: deps.tesseract_ok
        ? 'Words on scanned pages and in pictures can be read.'
        : `Scanned pages and pictures cannot be read until this works. Names on them will not be found.${why}`,
    },
  ];
  // Older replies leave this out. Say nothing rather than guess.
  if (deps.ner_ok !== undefined) {
    rows.push({
      id: 'names',
      label: 'Name finder',
      ready: deps.ner_ok,
      detail: deps.ner_ok
        ? 'Names and other personal details can be found.'
        : 'The app cannot redact safely without it. Restart the app, or install it again.',
    });
  }
  return rows;
}
