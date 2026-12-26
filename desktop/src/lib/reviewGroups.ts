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
  /** Other spellings of the same text to the engine ("YOUNG", "Smith Jones"). */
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

/** The same letters in the capitals a reader would most expect it to cover. */
function otherCase(text: string): string | null {
  const capitalised = text.charAt(0).toUpperCase() + text.slice(1).toLowerCase();
  const other = text === capitalised ? text.toUpperCase() : capitalised;
  return other === text ? null : other;
}

/** “li” will not remove “Li”. Null when capitals make no difference (rule 7). */
export function exactCaseExample(typed: string): string | null {
  const text = typed.trim();
  if ([...text].length !== 2) return null;
  const other = otherCase(text);
  return other && `“${text}” will not remove “${other}”.`;
}

export function exactCaseNote(typed: string): string | null {
  const example = exactCaseExample(typed);
  return example && `Two-letter names are matched exactly as typed: ${example}`;
}

/**
 * What the engine treats as a gap between words: whitespace or any hyphen or
 * dash (`_PII_SEP` in src/core/redactor.py). JavaScript's \s also takes in the
 * byte-order mark, which Python's does not, and leaves out U+0085.
 */
const GAP = '(?:(?!\\uFEFF)\\s|[\\u0085\\-\\u2010-\\u2015])';
const GAPS = new RegExp(`${GAP}+`);

function wordsOf(text: string): string[] {
  return foldApostrophes(text.trim()).split(GAPS).filter(Boolean);
}

/** Runs of whitespace look like one space on screen, so they are shown as one. */
const tidySpaces = (text: string) => text.trim().replace(/\s+/g, ' ');

const DATE = /^(?:\d{1,2}[\s\-.]+\d{1,2}[\s\-.]+(?:\d{2}|\d{4})|\d{4}[\s\-.]+\d{1,2}[\s\-.]+\d{1,2})$/;

/**
 * The letters and digits of a reference or phone number, or null. The engine
 * finds such a number in any spacing (`number_core` in
 * src/core/number_forms.py; keep the two in step).
 */
export function numberCore(typed: string): string | null {
  const text = typed.normalize('NFKC').replace(/[\u2010-\u2015]/g, '-').trim();
  if (DATE.test(text)) return null;
  const core = text.replace(/[\s\-.()_\u200b]|^\+/g, '');
  const parts = /^([A-Za-z]{0,3})(\d+)[A-Za-z]?$/.exec(core);
  if (!parts) return null;
  return parts[2].length >= 6 || (parts[2].length >= 4 && parts[1].length >= 2) ? core.toUpperCase() : null;
}

/**
 * Two matches with the same key are one text to the engine: "Mei  Li" is
 * "Mei Li", and "Smith-Jones" is "Smith Jones" (`_pii_visible_in_text`).
 * "SmithJones" is not: it does not find the other two.
 */
export function groupKey(match: PIIMatch): string {
  const text = foldApostrophes(match.text.trim());
  if (isExactCase(text)) return `exact:${text}`;
  const number = numberCore(text);
  if (number) return `any:${number.toLowerCase()}`;
  // "Young" as a name leaves "young" alone; a hand-typed "young" does not
  // (rule 7a). They act differently, so they must stay separate rows.
  const words = wordsOf(text).join(' ') || text;
  return `${match.common_word ? 'capital' : 'any'}:${words.toLowerCase()}`;
}

/** What makes a number part of a longer one: a digit, or after a letter anything. */
const touching = (end: string) => (/\d/.test(end) ? '\\d' : '[A-Za-z0-9]');

/**
 * Finds a text the way `_pii_visible_in_text` does: whole words, any gap (or
 * none) between them, a possessive allowed, case by rules 7 and 7a. The text
 * searched must have its apostrophes folded.
 */
function finder(typed: string, commonWord: boolean): (haystack: string) => RegExpMatchArray[] {
  const words = wordsOf(typed).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
  if (words.length === 0) return () => [];
  const number = numberCore(typed);
  const pattern = new RegExp(
    (number ? `(?<!${touching(number[0])})${[...number].join('[\\s\\-\\u2010-\\u2015.()_\\u200b]{0,3}')}(?!${touching(number.slice(-1))})|` : '')
      + `(?<![A-Za-z0-9])${words.join(`${GAP}*`)}(?:'s)?(?![A-Za-z0-9])`,
    isExactCase(typed) ? 'g' : 'gi',
  );
  return (haystack) => [...haystack.matchAll(pattern)]
    .filter((hit) => !commonWord || hit[0] !== hit[0].toLowerCase());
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
    const text = tidySpaces(match.text);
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

/** Why an unticked row does not simply stay readable. */
export interface StillRemoved {
  /** Every word of it goes. Otherwise only part of it does. */
  whole: boolean;
  /** The ticked rows that remove it. */
  by: ReviewGroup[];
}

const squash = (text: string) => wordsOf(text).join('').toLowerCase();

/**
 * Unticked rows the engine removes all the same, by row key. A ticked "Mei"
 * and "Li" take out "Mei Li" too: a ticked text goes everywhere it appears
 * (rule 11a), including inside a longer one.
 */
export function stillRemoved(
  groups: ReviewGroup[], docPath: string, selections: Record<string, boolean>,
): Map<string, StillRemoved> {
  const out = new Map<string, StillRemoved>();
  const ticked: { group: ReviewGroup; squashed: string; find: ReturnType<typeof finder> }[] = [];
  const unticked: ReviewGroup[] = [];
  for (const group of groups) {
    if (groupState(group, docPath, selections) === 'none') unticked.push(group);
    else ticked.push({ group, squashed: squash(group.text), find: finder(group.text, group.commonWord) });
  }
  for (const group of unticked) {
    const forms = [group.text, ...group.alsoWritten].map((form) => {
      const text = foldApostrophes(form);
      return { text, squashed: squash(text), gone: new Array<boolean>(text.length).fill(false) };
    });
    const by = ticked.filter(({ squashed, find }) => {
      let hit = false;
      for (const form of forms) {
        // A quick test first: a long list makes millions of pairs.
        if (!form.squashed.includes(squashed)) continue;
        for (const m of find(form.text)) {
          hit = true;
          form.gone.fill(true, m.index, m.index! + m[0].length);
        }
      }
      return hit;
    }).map((t) => t.group);
    if (by.length === 0) continue;
    const whole = forms.every(({ text, gone }) =>
      [...text.matchAll(/[\p{L}\p{N}]/gu)].every((c) => gone[c.index]));
    out.set(group.key, { whole, by });
  }
  return out;
}

/** What a run will take out of one document, counted in rows. */
export function removedItems(
  groups: ReviewGroup[], docPath: string, selections: Record<string, boolean>,
  still = stillRemoved(groups, docPath, selections),
): { items: ReviewGroup[]; notTicked: number; partly: number } {
  const whole = [...still.values()].filter((s) => s.whole).length;
  return {
    items: groups.filter((g) => groupState(g, docPath, selections) !== 'none' || still.get(g.key)?.whole),
    notTicked: whole,
    partly: still.size - whole,
  };
}

/** “Mei”, “Li” and “Vo” */
export function quotedList(texts: string[]): string {
  const quoted = texts.map((t) => `“${t}”`);
  return quoted.length < 2 ? quoted.join('')
    : `${quoted.slice(0, -1).join(', ')} and ${quoted[quoted.length - 1]}`;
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
  const plain = (t: string) => wordsOf(t).join(' ').toLowerCase();
  const q = plain(query);
  return groups.filter((g) =>
    (kind === 'all' || g.kinds.includes(kind))
    && (!q || [g.text, ...g.alsoWritten].some((t) => plain(t).includes(q))));
}

/** The kinds present, in a fixed order, with how many rows each has. */
export function kindCounts(groups: ReviewGroup[]): { kind: ReviewKind; count: number }[] {
  return KIND_ORDER
    .map((kind) => ({ kind, count: groups.filter((g) => g.kinds.includes(kind)).length }))
    .filter((k) => k.count > 0);
}

/**
 * The places detection found, one per line. It reports a text once per line,
 * so two mentions on one line are one place here: say "lines", not "places".
 */
export function detectedLines(group: ReviewGroup): ReviewPlace[] {
  const seen = new Set<string>();
  return group.places.filter((p) => {
    const line = `${p.page}:${p.line}`;
    if (p.manual || seen.has(line)) return false;
    seen.add(line);
    return true;
  });
}

export const onLines = (n: number) => `on ${n} ${n === 1 ? 'line' : 'lines'}`;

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
 * tells the engine the lowercase form is the name too (rule 7a). Nor does a
 * "Smith-Jones" row cover "Smith Jones": they share a row, but the search of a
 * PDF's text is literal about hyphens, so both spellings must be sent.
 */
export function findCoveringGroup(groups: ReviewGroup[], typed: string): ReviewGroup | null {
  const text = foldApostrophes(typed.trim());
  if (isExactCase(text)) return groups.find((g) => g.key === `exact:${text}`) ?? null;
  const written = (t: string) => foldApostrophes(tidySpaces(t)).toLowerCase();
  const covers = (caseRule: string) => groups.find((g) => g.key.startsWith(`${caseRule}:`)
    && [g.text, ...g.alsoWritten].some((t) => written(t) === written(text)));
  return covers('any') ?? (text === text.toLowerCase() ? null : covers('capital') ?? null);
}

/** Whole-word places in pasted text, under the engine's own matching rules. */
export function countInText(haystack: string, typed: string, commonWord: boolean): number {
  return finder(typed, commonWord)(foldApostrophes(haystack)).length;
}
