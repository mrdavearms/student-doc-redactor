/**
 * Fields the engine is adding that are not yet in types.ts (see
 * docs/excellence/PLAN.md, "Shared data contract"). Read them from `unknown`
 * and return safe defaults, so the screens work before and after they land.
 */

export type SkipReason = 'unsupported_type' | 'subfolder' | 'hidden_or_lock';

export interface SkippedGroups {
  unsupported: string[];
  subfolders: string[];
  /** A reason this screen does not know. Listed, never hidden. */
  other: string[];
  /** System and lock files (.DS_Store, ~$x.docx): counted, not named. */
  hiddenCount: number;
}

export interface UncheckedDocument {
  path: string;
  filename: string;
  /** Page numbers that could not be read. May be empty. */
  pages: number[];
}

const record = (v: unknown): Record<string, unknown> =>
  typeof v === 'object' && v !== null ? (v as Record<string, unknown>) : {};

const list = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);

export function skippedGroups(conversion: unknown): SkippedGroups {
  const groups: SkippedGroups = { unsupported: [], subfolders: [], other: [], hiddenCount: 0 };
  for (const item of list(record(conversion).skipped_files)) {
    const { name, reason } = record(item);
    if (typeof name !== 'string') continue;
    if (reason === 'hidden_or_lock') groups.hiddenCount += 1;
    else if (reason === 'unsupported_type') groups.unsupported.push(name);
    else if (reason === 'subfolder') groups.subfolders.push(name);
    else groups.other.push(name);
  }
  return groups;
}

/** Skipped entries worth naming to the user (system files are not). */
export function namedSkipCount(g: SkippedGroups): number {
  return g.unsupported.length + g.subfolders.length + g.other.length;
}

/** Documents with any page that could not be read, or flagged as such. */
export function uncheckedDocuments(detection: unknown): UncheckedDocument[] {
  const out: UncheckedDocument[] = [];
  for (const item of list(record(detection).documents)) {
    const doc = record(item);
    const pages = list(doc.unread_pages).filter((p): p is number => typeof p === 'number');
    if (pages.length === 0 && doc.not_fully_checked !== true) continue;
    out.push({
      path: String(doc.path ?? ''),
      filename: String(doc.filename ?? doc.path ?? 'A document'),
      pages,
    });
  }
  return out;
}

/** "page 2", "pages 2 and 5", "pages 1, 2 and 5". */
export function pagesPhrase(pages: number[]): string {
  if (pages.length === 0) return 'some pages';
  if (pages.length === 1) return `page ${pages[0]}`;
  return `pages ${pages.slice(0, -1).join(', ')} and ${pages[pages.length - 1]}`;
}
