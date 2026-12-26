import { expect, it } from 'vitest';
import { readCleanText } from '../src/lib/finishPaste';
import type { CleanTextResult } from '../src/types';

const reply = { text: 'x', replacements: 1, leftovers: [], key_entries: [], ambiguity_notes: [], leftover_name_warnings: [] };

it('asks for a look unless the engine says there is no need', () => {
  const ask = (extra: object) => readCleanText({ ...reply, ...extra } as CleanTextResult).output.checkByEye;
  expect(ask({ check_by_eye: false })).toBe(false);
  expect(ask({ check_by_eye: true })).toBe(true);
  expect(ask({})).toBe(true);
});
