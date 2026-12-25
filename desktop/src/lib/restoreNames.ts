/**
 * Turns the labels in an AI tool's answer back into real names, using the name
 * key from a de-identify run. Pure functions: nothing here stores, logs or
 * sends anything. The values are REAL NAMES (rule 63): callers keep them in
 * component state only.
 */

/** label (as the key writes it, with brackets) -> real name */
export type NameKey = Map<string, string>;

export type KeyResult =
  /** `skippedLines`: line numbers, from 1, that hold something unreadable. */
  | { ok: true; key: NameKey; conflicts: string[]; skippedLines: number[] }
  | { ok: false; reason: 'empty' | 'not_a_key' | 'no_names' };

export interface Replaced { label: string; name: string; count: number }
export interface LooseMention { label: string; count: number; excerpts: string[] }

export interface RestoreResult {
  text: string;
  replaced: Replaced[];
  /**
   * Bracketed text that holds a label's words along with something else, so
   * the app cannot safely say which name belongs. Reported, never replaced.
   */
  checkThese: LooseMention[];
  /** Bracketed, label-like text the key does not hold. */
  unknownLabels: string[];
  /** In the key, and nowhere in the answer in any of the forms above. */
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

// "[Label] ->" with the name missing.
const NAMELESS_ROW = /^\[[^[\]]{1,80}\]\s*(?:->|=)$/;
const RULE = /^-+$/;
// The sections after the table. Any other line with a rule under it ends the
// table too, so a section added later is not read as names.
const SECTION = /^(?:NAMES SHARED BY MORE THAN ONE PERSON|WHICH FILE CAME FROM WHICH|END OF KEY)$/i;
// "Copy key" puts these straight after the names (PseudonymMap.ambiguity_notes).
const NOTE = /^(?:- )?".*" is shared by /;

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
  return inner.replace(/[\s_]+/g, ' ').trim().toLowerCase();
}

/** "Parent1", "parent_1", "Parent #1" and "Parent 1" are one label. */
function compact(inner: string): string {
  return fold(inner).replace(/ ?[#-]? ?(?=\d+$)/, '');
}

function buildKey(rows: [string, string][], skippedLines: number[] = []): KeyResult {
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
  return { ok: true, key, conflicts: [...conflicts], skippedLines };
}

export function parseKeyFile(text: string): KeyResult {
  const lines = text.replace(/^\uFEFF/, '').split(/\r\n|\r|\n/).map((l) => l.trim());
  if (lines.every((l) => l === '')) return { ok: false, reason: 'empty' };

  const heading = lines.findIndex((l) => TABLE_HEADING.test(l));
  const rows: [string, string][] = [];
  const skipped: number[] = [];
  // With the heading, every line of its table should be a name. Without it, only
  // a line that follows a name with no gap is known to belong to the table.
  let inTable = heading >= 0;
  for (let i = heading + 1; i < lines.length; i++) {
    const line = lines[i];
    const row = ROW.exec(line);
    if (row) {
      rows.push([row[1], row[2]]);
      inTable = true;
    } else if (SECTION.test(line) || (rows.length > 0 && line !== '' && !RULE.test(line) && RULE.test(lines[i + 1] ?? ''))) {
      break;
    } else if (line === '') {
      inTable = heading >= 0;
    } else if (!RULE.test(line) && !NOTE.test(line) && (inTable || NAMELESS_ROW.test(line))) {
      skipped.push(i + 1);
    }
  }

  if (rows.length === 0 && heading < 0) return { ok: false, reason: 'not_a_key' };
  return buildKey(rows, skipped);
}

export function keyFromEntries(entries: { label: string; real_name: string }[]): KeyResult {
  return buildKey(entries.map((e) => [e.label, e.real_name]));
}

// A bracketed expression in any of the shapes an AI tool hands back: plain,
// Markdown-escaped, full-width or typographic. It may be wrapped over a line
// but not over a blank one, and holds no nested brackets. The length limit and
// the excluded brackets keep the search quick on large input; a label in a
// longer or unclosed bracket is found by findLooseMentions.
const BRACKETED =
  /\\?[[［【〔⟦]((?:[^[\]［］【】〔〕⟦⟧\r\n]|(?:\r\n?|\n)(?![^\S\r\n]*[\r\n])){1,200})[\]］】〕⟧]/g;
// Directly followed by a link target: a Markdown link, not a label on its own.
const WEB_LINK = /^\((?:https?:|mailto:|www\.)/i;
const LOCAL_LINK = /^\([#/.]/;

// Zero-width and direction marks, which AI tools and web pages leave in text.
const INVISIBLE = /[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]/g;

/** What is inside a bracket, without Markdown marks, quote marks or line breaks. */
function cleanInner(raw: string): string {
  return raw
    .replace(INVISIBLE, '')
    .replace(/[\r\n]+[^\S\r\n]*>+/g, ' ')
    .replace(/[*`~\\]/g, '')
    .replace(/\s+/g, ' ')
    .replace(/^[ _]+|[ _]+$/g, '');
}

// Between two labels in one bracket: "Parent 1 and Parent 2", "Student, Parent 1".
const JOINER = /( and\/or | ?[,;/&+] ?(?:and |or )?| and | or )/i;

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

/** Labels sharing the same words: "Parent 1" and "Parent 2". */
interface Stem { pattern: RegExp; words: RegExp; byNumber: Map<number | null, string> }

function stemsOf(key: NameKey): Stem[] {
  const stems = new Map<string, Stem>();
  for (const label of key.keys()) {
    const [, words, digits] = /^(.*?)(?: ?(\d+))?$/.exec(fold(label.slice(1, -1)))!;
    let stem = stems.get(words);
    if (!stem) {
      const text = words.split(' ').map(escapeRegExp).join('[\\s_-]+');
      const and = '(?:\\s*[,/&+–—-]\\s*(?:(?:and|or)\\s+)?|\\s+(?:and|or|to)\\s+)#?';
      stem = {
        // The words, perhaps a plural or possessive, then any numbers:
        // "Parent 1", "Parent_1", "Parents 1 and 2".
        pattern: new RegExp(
          `(?<![\\p{L}\\p{N}])${text}(['’]?s|s['’])?(?:[\\s_#-]*(\\d+(?:${and}\\d+)*))?(?![\\p{L}\\p{N}])`, 'giu'),
        words: new RegExp(`(?<!\\p{L})${text}(?:['’]?s)?(?!\\p{L})`, 'iu'),
        byNumber: new Map(),
      };
      stems.set(words, stem);
    }
    stem.byNumber.set(digits ? Number(digits) : null, label);
  }
  return [...stems.values()];
}

/** "1 and 3" is 1 and 3; "1 to 3" is every numbered label between them too. */
function numbered(list: string, stem: Stem): string[] {
  const wanted = new Set((list.match(/\d+/g) ?? []).map(Number));
  for (const [, a, b] of list.matchAll(/(\d+)\s*(?:to|[–—-])\s*(?=#?(\d+))/gi)) {
    for (const n of stem.byNumber.keys()) if (n !== null && n >= Number(a) && n <= Number(b)) wanted.add(n);
  }
  return [...stem.byNumber].filter(([n]) => n !== null && wanted.has(n)).map(([, label]) => label);
}

/** The key's labels named in the words of one bracket. */
function labelsIn(inner: string, stems: Stem[]): string[] {
  return stems.flatMap((stem) => [...inner.matchAll(stem.pattern)].flatMap(([, ending, numbers]) => {
    if (numbers) return numbered(numbers, stem);
    const plain = stem.byNumber.get(null);
    return plain && !/^s/i.test(ending ?? '') ? [plain] : [];
  }));
}

function findLooseMentions(reply: string, key: NameKey, stems: Stem[]): LooseMention[] {
  // Blank out everything bracketed, keeping positions for the excerpts.
  const bare = reply.replace(BRACKETED, (m) => ' '.repeat(m.length));
  const found = new Map<string, LooseMention>();
  for (const stem of stems) {
    const plain = stem.byNumber.get(null);
    for (const m of bare.matchAll(stem.pattern)) {
      const [text, ending, numbers] = m;
      // One "Parent 1, 2 days later" is one parent; "Parents 1 and 2" is two.
      const plural = /^s/i.test(ending ?? '');
      const labels = numbers ? numbered(plural ? numbers : /^\d+/.exec(numbers)![0], stem) : [];
      // "Parent 1" is a label in any case. "Student" is usually just the word,
      // so only its own capitals, away from the start of a sentence, count.
      if (labels.length === 0 && plain && !plural
        && text.replace(/\s+/g, ' ').startsWith(plain.slice(1, -1)) && !startsSentence(bare, m.index)) labels.push(plain);
      for (const label of labels) addMention(found, label, reply, m.index, m.index + text.length);
    }
  }
  return [...key.keys()].flatMap((label) => found.get(label) ?? []);
}

function addMention(to: Map<string, LooseMention>, label: string, reply: string, start: number, end: number) {
  let mention = to.get(label);
  if (!mention) to.set(label, mention = { label, count: 0, excerpts: [] });
  mention.count++;
  if (mention.excerpts.length < 3) mention.excerpts.push(excerpt(reply, start, end));
}

/** A numbered role from any key: "Teacher 3 (maths)". */
const NUMBERED_ROLE = new RegExp(`(?<!\\p{L})(?:${[...ROLE_STEMS].join('|')})s?[ _#-]*\\d`, 'iu');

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

  const stems = stemsOf(key);
  const counts = new Map<string, number>();
  const checks = new Map<string, LooseMention>();
  const present = new Set<string>();
  const unknown = new Set<string>();
  const irreversible = new Map<string, string>();

  /** The key's label for exactly these words, and any possessive after them. */
  const resolve = (words: string): { label: string; possessive: string } | null => {
    // "[Student's]": the possessive belongs outside the label.
    const possessive = /['’]s$/.exec(words)?.[0] ?? '';
    const inner = possessive ? words.slice(0, -possessive.length) : words;
    // The key's own spelling wins; then the engine's generic labels as it
    // writes them ("[organisation]" is not the key's "[Organisation]").
    const label = byExact.get(inner)
      ?? (GENERIC_EXACT.has(inner) ? undefined : byFolded.get(compact(inner)));
    return label ? { label, possessive } : null;
  };
  const isGeneric = (words: string) => GENERIC_FOLDED.has(fold(words).replace(/ ?\d+$/, ''));

  const text = reply.replace(BRACKETED, (whole: string, raw: string, offset: number) => {
    const after = reply.slice(offset + whole.length, offset + whole.length + 10);
    const webLink = WEB_LINK.test(after);
    const localLink = LOCAL_LINK.test(after);
    const inner = cleanInner(raw);

    // One label, or several joined by "and", "or" or a comma.
    const parts = resolve(inner) ? [inner] : inner.split(JOINER);
    if (!webLink) {
      const labels = parts.map((part, i) => (i % 2 === 0 ? resolve(part) : null));
      if (labels.every((found, i) => i % 2 === 1 || found)) {
        const names = parts.map((part, i) => {
          const found = labels[i];
          if (!found) return part;
          counts.set(found.label, (counts.get(found.label) ?? 0) + 1);
          return key.get(found.label)! + found.possessive;
        }).join('');
        // A link inside the document keeps working, with the name as its words.
        return localLink ? `[${names}]` : names;
      }
      if (parts.every((part, i) => i % 2 === 1 || isGeneric(part))) {
        parts.forEach((part, i) => {
          if (i % 2 === 0 && !irreversible.has(fold(part))) irreversible.set(fold(part), `[${part}]`);
        });
        return whole;
      }
    }

    const named = labelsIn(inner, stems);
    named.forEach((label) => present.add(label));
    if (named.length === 0 && !webLink && !localLink && looksLikeALabel(inner, keyStems)) {
      unknown.add(`[${inner}]`);
    } else if (named.length > 0 || stems.some((s) => s.words.test(inner.replace(/_/g, ' '))) || NUMBERED_ROLE.test(inner)) {
      addMention(checks, whole.replace(/\s+/g, ' '), reply, offset, offset + whole.length);
    }
    return whole;
  });

  const replaced: Replaced[] = [...key]
    .filter(([label]) => counts.has(label))
    .map(([label, name]) => ({ label, name, count: counts.get(label)! }));
  const looseMentions = findLooseMentions(reply, key, stems);
  looseMentions.forEach((m) => present.add(m.label));

  return {
    text,
    replaced,
    checkThese: [...checks.values()],
    unknownLabels: [...unknown],
    unusedLabels: [...key.keys()].filter((label) => !counts.has(label) && !present.has(label)),
    looseMentions,
    irreversibleLabels: [...irreversible.values()],
  };
}
