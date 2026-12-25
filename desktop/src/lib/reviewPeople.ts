/**
 * Why a role typed on the "Who's who?" screen was not used.
 *
 * The engine decides (PseudonymMap.sanitise_custom_role) and says no by giving
 * the person the ordinary "[Other person]" label. The screen compares the label
 * it got back with the one asked for, so a refusal is shown, not swallowed.
 */
export const MAX_ROLE_LENGTH = 30;

/** The label's words as the engine would write them. */
function expectedStem(typed: string): string {
  const cleaned = typed.trim().split(/\s+/).join(' ');
  return cleaned.charAt(0).toUpperCase() + cleaned.slice(1);
}

/** Null when the role was used, otherwise what to tell the teacher. */
export function roleRefusal(typed: string, label: string | undefined): string | null {
  const stem = expectedStem(typed);
  if (!stem || label === undefined) return null;
  if (label === `[${stem}]`) return null;
  if (label.startsWith(`[${stem} `) && /^\d+\]$/.test(label.slice(stem.length + 2))) return null;
  if (stem.length > MAX_ROLE_LENGTH || !/^[A-Za-z][A-Za-z '’-]*$/.test(stem)) {
    return `This role can’t be used. Use letters, spaces, hyphens and apostrophes only, up to ${MAX_ROLE_LENGTH} characters.`;
  }
  return 'This role can’t be used because it contains someone’s name. Describe the role without naming anyone, for example “Speech pathologist”.';
}
