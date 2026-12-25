/**
 * Turns the labels in an AI tool's answer back into real names, using the name
 * key from a de-identify run. Pure functions: nothing here stores, logs or
 * sends anything. The values are REAL NAMES (rule 63): callers keep them in
 * component state only.
 */

/** label (as the key writes it, with brackets) -> real name */
export type NameKey = Map<string, string>;

export type KeyResult =
  | { ok: true; key: NameKey; conflicts: string[] }
  | { ok: false; reason: 'empty' | 'not_a_key' | 'no_names' };

export interface Replaced { label: string; name: string; count: number }
export interface LooseMention { label: string; count: number; excerpts: string[] }

export interface RestoreResult {
  text: string;
  replaced: Replaced[];
  /** Bracketed, label-like text the key does not hold. */
  unknownLabels: string[];
  unusedLabels: string[];
  /** A label written without brackets. Reported, never replaced. */
  looseMentions: LooseMention[];
  /** Labels that stand for many different values, so cannot be turned back. */
  irreversibleLabels: string[];
}

// The key file's table heading (deidentification_service._write_key_file).
const TABLE_HEADING = /^LABEL\s*->\s*REAL NAME$/i;
// "[Label]  ->  Name" (key file) or "[Label] = Name" (the pasted-text screen's
// "Copy key").
const ROW = /^(\[[^[\]]{1,80}\])\s*(?:->|=)\s*(\S.*)$/;

// Labels the engine uses for things that have no single answer
// (pseudonym_map.CATEGORY_LABELS, the fallbacks and the shared surname), in the
// case the engine writes them.
const GENERIC = [
  'phone', 'email', 'address', 'date of birth', 'Medicare number', 'student ID',
  'student number', 'Centrelink CRN', 'NDIS number', 'ABN', 'passport number',
  'location', 'date', 'name', 'redacted', 'organisation', 'Family name',
];
const GENERIC_EXACT = new Set(GENERIC);
const GENERIC_FOLDED = new Set(GENERIC.map((g) => g.toLowerCase()));

// Role stems the engine can emit (pseudonym_map.ROLE_LABELS), to spot a label
// from some other key even when an AI has lowercased it.
const ROLE_STEMS = new Set([
  'student', 'organisation', 'parent', 'carer', 'family member', 'teacher',
  'school staff', 'health professional', 'support worker', 'other student',
  'other person',
]);

function fold(inner: string): string {
  return inner.replace(/\s+/g, ' ').trim().toLowerCase();
}

/** "Parent1", "parent  1" and "Parent 1" are one label. */
function compact(inner: string): string {
  return fold(inner).replace(/ (?=\d+$)/, '');
}

function buildKey(rows: [string, string][]): KeyResult {
  const key: NameKey = new Map();
  const conflicts = new Set<string>();
  for (const [label, name] of rows) {
    const held = key.get(label);
    // Two names for one label: guessing could put the wrong child in a report.
    if (held !== undefined && held !== name) conflicts.add(label);
    key.set(label, name);
  }
  conflicts.forEach((label) => key.delete(label));
  if (key.size === 0 && conflicts.size === 0) return { ok: false, reason: 'no_names' };
  return { ok: true, key, conflicts: [...conflicts] };
}

export function parseKeyFile(text: string): KeyResult {
  const lines = text.replace(/^\uFEFF/, '').split(/\r\n|\r|\n/).map((l) => l.trim());
  if (lines.every((l) => l === '')) return { ok: false, reason: 'empty' };

  const heading = lines.findIndex((l) => TABLE_HEADING.test(l));
  const rows: [string, string][] = [];
  // With the heading, only its table counts: the later sections also hold "->".
  for (let i = heading + 1; i < lines.length; i++) {
    const row = ROW.exec(lines[i]);
    if (row) rows.push([row[1], row[2]]);
    else if (heading >= 0 && lines[i] !== '' && !/^-+$/.test(lines[i])) break;
  }

  if (rows.length === 0 && heading < 0) return { ok: false, reason: 'not_a_key' };
  return buildKey(rows);
}

export function keyFromEntries(entries: { label: string; real_name: string }[]): KeyResult {
  return buildKey(entries.map((e) => [e.label, e.real_name]));
}

// A bracketed expression in any of the shapes an AI tool hands back: plain,
// Markdown-escaped, full-width or typographic. No nesting and no line breaks,
// which also keeps the search linear on large input.
const BRACKETED =
  /\\?[[［【〔⟦]([^[\]［］【】〔〕⟦⟧\\\r\n]{1,80})\\?[\]］】〕⟧]/g;
// Directly followed by a link target: a Markdown link, not a label.
const LINK_TARGET = /^\((?:https?:|mailto:|www\.|[#/.])/i;

function looksLikeALabel(inner: string, keyStems: Set<string>): boolean {
  const words = inner.split(' ');
  if (words.length > 5) return false;
  const stem = inner.replace(/ ?\d+$/, '').toLowerCase();
  if (ROLE_STEMS.has(stem) || keyStems.has(stem)) return true;
  // Capitalised words, perhaps numbered: "[Teacher 3]", "[School nurse]".
  return /^\p{Lu}[\p{L}'’ -]+(?: ?\d+)?$/u.test(inner) && stem !== 'sic';
}

const escapeRegExp = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

function excerpt(text: string, start: number, end: number): string {
  const from = Math.max(0, start - 30);
  const to = Math.min(text.length, end + 30);
  const middle = text.slice(from, to).replace(/\s+/g, ' ').trim();
  return `${from > 0 ? '…' : ''}${middle}${to < text.length ? '…' : ''}`;
}

/** Whether a capital at `index` is only there because a sentence or line starts. */
function startsSentence(text: string, index: number): boolean {
  let i = index - 1;
  while (i >= 0 && ' \t*_#>"“(-•'.includes(text[i])) i--;
  return i < 0 || '.!?:\r\n'.includes(text[i]);
}

function findLooseMentions(reply: string, key: NameKey): LooseMention[] {
  // Blank out everything bracketed, keeping positions for the excerpts.
  const bare = reply.replace(BRACKETED, (m) => ' '.repeat(m.length));
  const found: LooseMention[] = [];
  for (const label of key.keys()) {
    const inner = label.slice(1, -1);
    const numbered = /\d$/.test(inner);
    // "Parent 1" is a label in any case. "Student" is usually just the word, so
    // only its capitalised form away from the start of a sentence is reported.
    const pattern = new RegExp(
      `(?<![\\p{L}\\p{N}_])${escapeRegExp(inner)}(?![\\p{L}\\p{N}_])`,
      numbered ? 'giu' : 'gu',
    );
    const mention: LooseMention = { label, count: 0, excerpts: [] };
    for (const m of bare.matchAll(pattern)) {
      if (!numbered && startsSentence(bare, m.index)) continue;
      mention.count++;
      if (mention.excerpts.length < 3) {
        mention.excerpts.push(excerpt(reply, m.index, m.index + m[0].length));
      }
    }
    if (mention.count > 0) found.push(mention);
  }
  return found;
}

export function restoreNames(reply: string, key: NameKey): RestoreResult {
  const byExact = new Map<string, string>();
  const byFolded = new Map<string, string>();
  const keyStems = new Set<string>();
  for (const label of key.keys()) {
    const inner = label.slice(1, -1);
    byExact.set(inner, label);
    byFolded.set(compact(inner), label);
    keyStems.add(fold(inner).replace(/ ?\d+$/, ''));
  }

  const counts = new Map<string, number>();
  const unknown = new Set<string>();
  const irreversible = new Map<string, string>();

  const text = reply.replace(BRACKETED, (whole: string, raw: string, offset: number) => {
    if (LINK_TARGET.test(reply.slice(offset + whole.length, offset + whole.length + 10))) return whole;
    let inner = raw.replace(/^[\s*_]+|[\s*_]+$/g, '').replace(/\s+/g, ' ');
    // "[Student's]": the possessive belongs outside the label.
    const possessive = /['’]s$/.exec(inner)?.[0] ?? '';
    if (possessive) inner = inner.slice(0, -possessive.length);

    // The key's own spelling wins; then the engine's generic labels as it
    // writes them ("[organisation]" is not the key's "[Organisation]").
    let label = byExact.get(inner);
    if (!label && !GENERIC_EXACT.has(inner)) label = byFolded.get(compact(inner));
    if (label) {
      counts.set(label, (counts.get(label) ?? 0) + 1);
      return key.get(label)! + possessive;
    }

    if (GENERIC_FOLDED.has(inner.toLowerCase())) {
      const folded = inner.toLowerCase();
      if (!irreversible.has(folded)) irreversible.set(folded, `[${inner}]`);
    } else if (
      looksLikeALabel(inner, keyStems)
      // "[Student, Parent 1]": a label tucked into something longer.
      || [...byExact.keys()].some((k) => new RegExp(`\\b${escapeRegExp(k)}\\b`).test(inner) && /[,;/&+]/.test(inner))
    ) {
      unknown.add(`[${inner}]`);
    }
    return whole;
  });

  const replaced: Replaced[] = [...key]
    .filter(([label]) => counts.has(label))
    .map(([label, name]) => ({ label, name, count: counts.get(label)! }));

  return {
    text,
    replaced,
    unknownLabels: [...unknown],
    unusedLabels: [...key.keys()].filter((label) => !counts.has(label)),
    looseMentions: findLooseMentions(reply, key),
    irreversibleLabels: [...irreversible.values()],
  };
}
