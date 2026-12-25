/**
 * One review row per distinct text per document.
 *
 * Detection reports a name once per line it appears on, but the engine
 * removes a selected text everywhere in the document (CLAUDE.md rule 11a).
 * A tick box per occurrence therefore promised a choice that did not exist:
 * unticking one of thirty "Mei" rows changed nothing. Rows are grouped here by
 * the text as the engine compares it.
 *
 * This is a VIEW. The selection is still stored per match
 * (`"<docPath>_<index>"`), and that is still what is sent to the engine.
 */
import type { PIIMatch, WorkflowMode } from '../types';
import { friendlyCategory, isPreselected } from './categories';

export type ReviewKind =
  | 'manual' | 'name' | 'phone' | 'email' | 'address' | 'date' | 'id' | 'place' | 'other';

/** 'mixed' = ticked in some places only. The engine still removes it everywhere. */
export type GroupState = 'all' | 'none' | 'mixed';

export interface ReviewPlace {
  page: number;
  line: number;
  context: string;
  /** The text exactly as written at this place. */
  text: string;
  manual: boolean;
}

export interface ReviewGroup {
  /** Unique within the document. */
  key: string;
  /** The text to show: as first written. */
  text: string;
  /** Other spellings in the row that differ only by capitals ("YOUNG"). */
  alsoWritten: string[];
  /** Positions in the document's match list, ascending. */
  indices: number[];
  /** Plain-word categories, no repeats. */
  categories: string[];
  kinds: ReviewKind[];
  places: ReviewPlace[];
  /** Pages it was detected on, ascending. Manual items name no place. */
  pages: number[];
  /** Matched only when not all lowercase (rule 7a). */
  commonWord: boolean;
  manual: boolean;
  /** How sure the best detection was: 'high' | 'medium' | 'low'. */
  confidence: string;
}

export const KIND_LABELS: Record<ReviewKind, string> = {
  manual: 'Added by you',
  name: 'People’s names',
  phone: 'Phone numbers',
  email: 'Email addresses',
  address: 'Addresses',
  date: 'Dates',
  id: 'ID and reference numbers',
  place: 'Organisations and places',
  other: 'Other',
};

const KIND_ORDER = Object.keys(KIND_LABELS) as ReviewKind[];

export function matchKey(docPath: string, index: number): string {
  return `${docPath}_${index}`;
}

/** Straight and curly apostrophes are one character to the engine (rule 9). */
export function foldApostrophes(text: string): string {
  return text.replace(/[’‘]/g, "'");
}

/** Two characters or fewer match exactly as written (rule 7). */
export function isExactCase(text: string): boolean {
  return [...text.trim()].length <= 2;
}

/** Two matches with the same key are one text to the engine. */
export function groupKey(match: PIIMatch): string {
  const text = foldApostrophes(match.text.trim());
  if (isExactCase(text)) return `exact:${text}`;
  // "Young" as a name leaves "young" alone; a hand-typed "young" does not
  // (rule 7a). They act differently, so they must stay separate rows.
  return `${match.common_word ? 'capital' : 'any'}:${text.toLowerCase()}`;
}

export function kindOf(category: string, source = ''): ReviewKind {
  const c = category.toLowerCase();
  if (source === 'manual' || c === 'manual') return 'manual';
  if (/organi[sz]ation|location/.test(c)) return 'place';
  if (/email/.test(c)) return 'email';
  if (/phone/.test(c)) return 'phone';
  if (/address/.test(c)) return 'address';
  if (/date/.test(c)) return 'date';
  if (/medicare|crn|student id|ndis|abn|passport/.test(c)) return 'id';
  if (/name|person|parent|family/.test(c)) return 'name';
  return 'other';
}

/** Category in words a teacher can judge. */
export function plainCategory(category: string): string {
  if (category === 'Manual') return 'Added by you';
  const friendly = friendlyCategory(category);
  if (friendly !== category) return friendly;
  if (/\(NER\)$/.test(category)) return 'Other (found automatically)';
  return category.replace('(user-provided)', '(name you entered)').replace('Parent/Guardian', 'Parent or guardian');
}

/** Counts under the words shown for each category, most first. */
export function countsInPlainWords(counts: Record<string, number>): [string, number][] {
  const plain = new Map<string, number>();
  for (const [category, n] of Object.entries(counts)) {
    const words = plainCategory(category);
    plain.set(words, (plain.get(words) ?? 0) + n);
  }
  return [...plain].sort(([, a], [, b]) => b - a);
}

const CONFIDENCE_RANK: Record<string, number> = { low: 0, medium: 1, high: 2 };

export function groupMatches(matches: PIIMatch[]): ReviewGroup[] {
  const byKey = new Map<string, ReviewGroup>();
  matches.forEach((match, index) => {
    const key = groupKey(match);
    const text = match.text.trim();
    let group = byKey.get(key);
    if (!group) {
      group = {
        key, text, alsoWritten: [], indices: [], categories: [], kinds: [], places: [],
        pages: [], commonWord: Boolean(match.common_word), manual: false,
        confidence: match.confidence_label,
      };
      byKey.set(key, group);
    }
    const manual = match.source === 'manual';
    group.indices.push(index);
    if (text !== group.text && !group.alsoWritten.includes(text)) group.alsoWritten.push(text);
    const category = plainCategory(match.category);
    if (!group.categories.includes(category)) group.categories.push(category);
    const kind = kindOf(match.category, match.source);
    if (!group.kinds.includes(kind)) group.kinds.push(kind);
    group.places.push({
      page: match.page_num, line: match.line_num, context: match.context, text: match.text, manual,
    });
    if (!manual && !group.pages.includes(match.page_num)) group.pages.push(match.page_num);
    if (manual) group.manual = true;
    if ((CONFIDENCE_RANK[match.confidence_label] ?? 0) > (CONFIDENCE_RANK[group.confidence] ?? 0)) {
      group.confidence = match.confidence_label;
    }
  });

  const groups = [...byKey.values()];
  for (const g of groups) {
    g.pages.sort((a, b) => a - b);
    g.places.sort((a, b) => Number(a.manual) - Number(b.manual) || a.page - b.page || a.line - b.line);
  }
  // Items added by hand first, so a new one is seen; otherwise the engine's order.
  return groups.sort((a, b) => Number(b.manual) - Number(a.manual));
}

/** Truthy, not `?? true`: the screen must show what will be sent. */
export function groupState(
  group: ReviewGroup, docPath: string, selections: Record<string, boolean>,
): GroupState {
  const on = group.indices.filter((i) => selections[matchKey(docPath, i)]).length;
  if (on === 0) return 'none';
  return on === group.indices.length ? 'all' : 'mixed';
}

export function groupSelectionKeys(groups: ReviewGroup[], docPath: string): string[] {
  return groups.flatMap((g) => g.indices.map((i) => matchKey(docPath, i)));
}

/** De-identify leaves some low-precision guesses unticked (rule 54a). */
export function leftOutByDefault(group: ReviewGroup, matches: PIIMatch[], mode: WorkflowMode): boolean {
  return group.indices.every((i) => !isPreselected(matches[i].category, mode));
}

export function filterGroups(
  groups: ReviewGroup[], query: string, kind: ReviewKind | 'all',
): ReviewGroup[] {
  const q = foldApostrophes(query.trim()).toLowerCase();
  return groups.filter((g) =>
    (kind === 'all' || g.kinds.includes(kind))
    && (!q || [g.text, ...g.alsoWritten].some((t) => foldApostrophes(t).toLowerCase().includes(q))));
}

/** The kinds present, in a fixed order, with how many rows each has. */
export function kindCounts(groups: ReviewGroup[]): { kind: ReviewKind; count: number }[] {
  return KIND_ORDER
    .map((kind) => ({ kind, count: groups.filter((g) => g.kinds.includes(kind)).length }))
    .filter((k) => k.count > 0);
}

/** "page 3", "pages 1, 2 and 7", "pages 1 to 9 and 12". */
export function pagesPhrase(pages: number[]): string {
  const sorted = [...new Set(pages)].sort((a, b) => a - b);
  if (sorted.length === 0) return '';
  const runs: string[] = [];
  for (let i = 0; i < sorted.length;) {
    let j = i;
    while (j + 1 < sorted.length && sorted[j + 1] === sorted[j] + 1) j++;
    if (j - i >= 2) runs.push(`${sorted[i]} to ${sorted[j]}`);
    else for (let k = i; k <= j; k++) runs.push(String(sorted[k]));
    i = j + 1;
  }
  const list = runs.length === 1 ? runs[0] : `${runs.slice(0, -1).join(', ')} and ${runs[runs.length - 1]}`;
  return `${sorted.length === 1 ? 'page' : 'pages'} ${list}`;
}

/**
 * The existing row that already covers a typed text, or null when it must be
 * added. A "Young" row does not cover a typed "young": typing it in lowercase
 * tells the engine the lowercase form is the name too (rule 7a).
 */
export function findCoveringGroup(groups: ReviewGroup[], typed: string): ReviewGroup | null {
  const text = foldApostrophes(typed.trim());
  if (isExactCase(text)) return groups.find((g) => g.key === `exact:${text}`) ?? null;
  const lower = text.toLowerCase();
  const anyCase = groups.find((g) => g.key === `any:${lower}`);
  if (anyCase) return anyCase;
  return text === lower ? null : groups.find((g) => g.key === `capital:${lower}`) ?? null;
}

/** Whole-word places in pasted text, under the engine's case rules. */
export function countInText(haystack: string, typed: string, commonWord: boolean): number {
  const text = foldApostrophes(typed.trim());
  const escaped = text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/\s+/g, '\\s+');
  const pattern = new RegExp(`(?<![A-Za-z0-9])${escaped}(?![A-Za-z0-9])`, isExactCase(text) ? 'g' : 'gi');
  const found = foldApostrophes(haystack).match(pattern) ?? [];
  return commonWord ? found.filter((f) => f !== f.toLowerCase()).length : found.length;
}
