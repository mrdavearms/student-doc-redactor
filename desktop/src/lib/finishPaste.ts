/** Splits a pasted-text reply into the names to hold and the facts to show. */
import type { CleanTextResult, KeyEntry } from '../types';

const strings = (v: unknown): string[] | null =>
  (Array.isArray(v) && v.every((x) => typeof x === 'string') ? v : null);
const count = (v: unknown): number | null =>
  (typeof v === 'number' && Number.isInteger(v) && v >= 0 ? v : null);

/** Anything the engine left out, or sent as the wrong type, becomes "not known". */
export function readCleanText(reply: CleanTextResult) {
  if (typeof reply?.text !== 'string') throw new Error('Cleaning text failed: no text in the reply');
  const leftovers = strings(reply.leftovers);
  const possibleNames = strings(reply.leftover_name_warnings);
  const entries = Array.isArray(reply.key_entries) ? reply.key_entries : [];
  const names = {
    leftovers: leftovers ?? [],
    leftover_name_warnings: possibleNames ?? [],
    ambiguity_notes: strings(reply.ambiguity_notes) ?? [],
    key_entries: entries.filter((k): k is KeyEntry =>
      typeof k?.label === 'string' && typeof k?.real_name === 'string'),
  };
  return {
    names,
    output: {
      text: reply.text,
      replacements: count(reply.replacements),
      leftoverCount: leftovers === null ? null : leftovers.length,
      // Counts only: the names themselves never go in the store (rule 63).
      possibleNameCount: possibleNames === null ? null : possibleNames.length,
      checkByEye: reply.check_by_eye !== false,
    },
  };
}
