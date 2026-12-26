/**
 * The one line at the top of each completion screen, worded from the facts.
 *
 * Green (`success`) is returned for one case only: every document was written,
 * checked, and leaves nothing for the teacher to look at. A fact that is
 * missing counts as unknown, never as fine.
 */
export type VerdictTone = 'danger' | 'warning' | 'success';

export interface Verdict {
  tone: VerdictTone;
  title: string;
  detail: string;
}

export interface VerdictDocument {
  name: string;
  success: boolean;
  quarantined: boolean;
  verificationFailed: boolean;
  /** `undefined` means the engine did not say. */
  notFullyChecked: boolean | undefined;
  unreadPages: number[] | undefined;
  /** Items blacked out or replaced. */
  itemCount: number;
  /** The engine asked for a look at scanned pages. */
  scanned: boolean;
  /** Text in the output that still looks like a name. */
  possibleNames: boolean;
  /** An older, unchecked file is still in the folder under a trusted name.
   *  `undefined` means a redaction result did not say. */
  staleOutput: boolean | undefined;
  /** Another file for this document, not made by this run, is beside the new one.
   *  `undefined` means the engine did not say. */
  earlierOutput: boolean | undefined;
  /** Ticked items nothing was removed for. */
  unmatched: number;
  /** The new file's own name may still name somebody. */
  nameInFileName: boolean;
  /** Part of the engine's answer was missing or unreadable. */
  incomplete: boolean;
}

export interface VerdictFacts {
  documents: VerdictDocument[];
  /** How many documents the run was given. */
  expectedCount: number;
  /** The engine's own count of clean results. */
  cleanCount: number | undefined;
  cancelled: boolean;
  /** Files in the chosen place that never reached the run; `null` if not known. */
  notLookedAt: number | null;
  verificationFailureCount: number;
  /** Already resolved: anything but an explicit `false` from the engine is true. */
  outputHoldsOriginals: boolean;
  /** The run as a whole reported scanned pages. */
  scannedPagesReported: boolean;
  /** Copies an earlier run left half checked in the output folder. */
  leftoverFiles: number;
  /** Part of the engine's answer about the run was missing or unreadable. */
  incomplete: boolean;
}

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const were = (n: number) => (n === 1 ? 'was' : 'were');

export function pagesText(pages: number[]): string {
  return `${pages.length === 1 ? 'page' : 'pages'} ${pages.join(', ')}`;
}

function listed(parts: string[], limit = 3): string {
  const shown = parts.slice(0, limit).join('; ');
  return parts.length > limit ? `${shown}; and ${parts.length - limit} more` : shown;
}

export function finishVerdict(facts: VerdictFacts): Verdict {
  const { documents: docs } = facts;
  // Starts the detail with a capital, unless it starts with a file's own name.
  const sentence = (parts: string[]) => {
    const text = listed(parts);
    return docs.some((d) => text.startsWith(d.name))
      ? `${text}.`
      : `${text.charAt(0).toUpperCase()}${text.slice(1)}.`;
  };

  // 1. Something failed or was set aside.
  const setAside = docs.filter((d) => d.quarantined || d.verificationFailed);
  const failed = docs.filter((d) => !d.success && !d.quarantined && !d.verificationFailed);
  const stale = docs.filter((d) => d.staleOutput === true);
  if (stale.length || setAside.length || failed.length || facts.verificationFailureCount > 0) {
    const why: string[] = [];
    if (stale.length) {
      why.push(`An older file that was not checked is still in the folder (${listed(stale.map((d) => d.name))})`);
    }
    if (setAside.length) {
      why.push(`${plural(setAside.length, 'document')} did not pass the check (${listed(setAside.map((d) => d.name))})`);
    }
    if (failed.length) {
      why.push(`${plural(failed.length, 'document')} could not be finished (${listed(failed.map((d) => d.name))})`);
    }
    if (!why.length) why.push('a check on the finished files did not pass');
    return { tone: 'danger', title: 'Do not share these files yet', detail: `${why.join('. ')}. The details are below.` };
  }

  // 2. Not fully checked, not looked at, or not known.
  const gaps: string[] = [];
  if (facts.cancelled) gaps.push('the run was stopped early');
  const missing = facts.expectedCount - docs.length;
  if (missing > 0) gaps.push(`${plural(missing, 'document')} ${missing === 1 ? 'has' : 'have'} no result`);
  // More results than the run says it had: the two cannot both be right.
  if (missing < 0) gaps.push('the counts from this run do not agree, so check the files yourself');
  for (const d of docs) {
    if (d.unreadPages?.length) gaps.push(`${d.name}: ${pagesText(d.unreadPages)} could not be read in full`);
    if (d.unmatched > 0) gaps.push(`${plural(d.unmatched, 'ticked item')} could not be found in ${d.name}`);
    if (d.unreadPages?.length || d.unmatched > 0) continue;
    if (d.notFullyChecked === true) gaps.push(`${d.name} was not fully checked`);
    else if (d.notFullyChecked === undefined || d.unreadPages === undefined) {
      gaps.push(`${d.name}: the app cannot confirm every page was read`);
    }
  }
  if (facts.notLookedAt === null) gaps.push('the app does not know whether any files were left out');
  else if (facts.notLookedAt > 0) {
    gaps.push(`${plural(facts.notLookedAt, 'file')} ${were(facts.notLookedAt)} not looked at`);
  }
  const unsure = docs.filter((d) => d.staleOutput === undefined);
  if (unsure.length) {
    gaps.push(`the app could not confirm that no older file is left in the folder (${listed(unsure.map((d) => d.name))})`);
  }
  const earlier = docs.filter((d) => d.earlierOutput === true);
  if (earlier.length) {
    gaps.push(`another file with a similar name, not made by this run, is also in the folder (${listed(earlier.map((d) => d.name))})`);
  }
  const earlierUnsure = docs.filter((d) => d.earlierOutput === undefined);
  if (earlierUnsure.length) {
    gaps.push(`the app could not confirm that no other file with a similar name is in the folder (${listed(earlierUnsure.map((d) => d.name))})`);
  }
  const partial = docs.filter((d) => d.incomplete);
  if (partial.length) gaps.push(`the app could not confirm the whole result for ${listed(partial.map((d) => d.name))}`);
  else if (facts.incomplete) gaps.push('the app could not confirm the whole result of this run');
  const expectedClean = docs.filter((d) => d.success && d.notFullyChecked === false).length;
  if (!gaps.length && (facts.cleanCount === undefined || facts.cleanCount !== expectedClean)) {
    gaps.push('the counts from this run do not agree, so check the files yourself');
  }
  if (gaps.length) {
    return { tone: 'warning', title: 'Checked, with gaps', detail: sentence(gaps) };
  }

  // 3. Everything was read, but there is something to look at.
  const look: string[] = [];
  const named = docs.filter((d) => d.nameInFileName);
  if (named.length) look.push(`the new file's own name may still show a name (${listed(named.map((d) => d.name))})`);
  if (facts.leftoverFiles > 0) {
    look.push(`${plural(facts.leftoverFiles, 'unfinished file')} from an earlier run ${facts.leftoverFiles === 1 ? 'is' : 'are'} in the folder`);
  }
  const names = docs.filter((d) => d.possibleNames);
  if (names.length) look.push(`something that looks like a name is still in ${listed(names.map((d) => d.name))}`);
  const untouched = docs.filter((d) => d.itemCount === 0);
  if (untouched.length) look.push(`nothing was removed from ${listed(untouched.map((d) => d.name))}`);
  const scanned = docs.filter((d) => d.scanned);
  if (scanned.length) look.push(`look at the pictures and scanned pages in ${listed(scanned.map((d) => d.name))}`);
  else if (facts.scannedPagesReported) look.push('look at the pictures and scanned pages');
  if (facts.outputHoldsOriginals) look.push('the output folder also holds your originals');
  if (!docs.length) look.push('no documents were processed');
  if (look.length) {
    return { tone: 'warning', title: 'Checked, but look before you share', detail: sentence(look) };
  }

  return {
    tone: 'success',
    title: docs.length === 1
      ? '1 document was checked and is ready'
      : `All ${docs.length} documents were checked and are ready`,
    detail: '',
  };
}

export interface PasteFacts {
  /** Items the engine could not confirm were removed; `null` if it did not say. */
  leftovers: number | null;
  /** Words that still look like names; `null` if that result is not to hand. */
  possibleNames: number | null;
  replacements: number | null;
  /** A selected name may still stand there with its letters spaced out. */
  checkByEye?: boolean;
}

const known = (n: unknown): n is number => typeof n === 'number' && Number.isInteger(n) && n >= 0;

export function pasteVerdict({ leftovers, possibleNames, replacements, checkByEye }: PasteFacts): Verdict {
  if (known(leftovers) && leftovers > 0) {
    return {
      tone: 'danger',
      title: 'Do not share this text yet',
      detail: `${plural(leftovers, 'item')} may still be visible.`,
    };
  }
  if (!known(leftovers) || !known(replacements)) {
    return {
      tone: 'warning',
      title: 'Checked, with gaps',
      detail: 'The app could not confirm that everything was removed. Read the text before you share it.',
    };
  }
  if (!known(possibleNames)) {
    return {
      tone: 'warning',
      title: 'Checked, with gaps',
      detail: 'The check for leftover names is not available. Read the text before you share it.',
    };
  }
  if (possibleNames > 0 || replacements === 0 || checkByEye) {
    return {
      tone: 'warning',
      title: 'Checked, but look before you share',
      detail: possibleNames > 0
        ? `${plural(possibleNames, 'word')} still ${possibleNames === 1 ? 'looks' : 'look'} like a name.`
        : checkByEye
        ? 'A name may still be there with its letters spaced out.'
        : 'Nothing was removed from your text.',
    };
  }
  return { tone: 'success', title: 'Your text was checked and is ready', detail: '' };
}
