/**
 * Every bracketed span holding a label's words is replaced or reported.
 * From the independent review: several forms were left alone in silence, and
 * the page then said the label was not in the answer.
 */
import { describe, it, expect } from 'vitest';
import { restoreNames } from '../src/lib/restoreNames';

const KEY = new Map([
  ['[Student]', 'Mei Li'], ['[Parent 1]', 'Grace Young'], ['[Parent 2]', 'Daniel Li'],
  ['[Family member]', 'Zachary Quillfeather'],
]);
const run = (reply: string) => restoreNames(reply, KEY);
const reported = (r: ReturnType<typeof run>) => r.checkThese.map((c) => c.label);

describe('safe forms are replaced', () => {
  it.each<[string, string, string[]]>([
    ['[Parent_1]', 'Grace Young', ['[Parent 1]']],
    ['[Parent\\_1]', 'Grace Young', ['[Parent 1]']],
    ['[Parent #1]', 'Grace Young', ['[Parent 1]']],
    ['[Parent-1]', 'Grace Young', ['[Parent 1]']],
    ['[Parent\n1] called', 'Grace Young called', ['[Parent 1]']],
    ['> [Parent\r\n> 1] called', '> Grace Young called', ['[Parent 1]']],
    ['[ Family \n member ]', 'Zachary Quillfeather', ['[Family member]']],
    ['[Family_member]', 'Zachary Quillfeather', ['[Family member]']],
    ['[Parent **1**]', 'Grace Young', ['[Parent 1]']],
    ['[Stu\u200bdent] [\u200fStudent\u200f]', 'Mei Li Mei Li', ['[Student]']],
    ['[Student](#a) x', '[Mei Li](#a) x', ['[Student]']],
    ['[Student](/notes)', '[Mei Li](/notes)', ['[Student]']],
    ['[Parent 1 and Parent 2] agreed.', 'Grace Young and Daniel Li agreed.', ['[Parent 1]', '[Parent 2]']],
    ['[Parent 1 or Parent 2]', 'Grace Young or Daniel Li', ['[Parent 1]', '[Parent 2]']],
    ['[Parent 1/Parent 2]', 'Grace Young/Daniel Li', ['[Parent 1]', '[Parent 2]']],
    ['[Student, Parent 1 and Parent 2]', 'Mei Li, Grace Young and Daniel Li', ['[Student]', '[Parent 1]', '[Parent 2]']],
    ["[Student & Parent 1's] home", "Mei Li & Grace Young's home", ['[Student]', '[Parent 1]']],
    ['【Parent 1 and Parent 2】', 'Grace Young and Daniel Li', ['[Parent 1]', '[Parent 2]']],
  ])('%j becomes %j', (reply, text, labels) => {
    const r = run(reply);
    expect(r.text).toBe(text);
    expect(r.replaced.map((x) => x.label)).toEqual(labels);
    expect([r.checkThese, r.unknownLabels, r.looseMentions]).toEqual([[], [], []]);
    expect(r.unusedLabels).toEqual([...KEY.keys()].filter((l) => !labels.includes(l)));
  });
});

describe('anything else holding a label’s words is left alone and reported', () => {
  it.each<[string, string[]]>([
    ['[Parents 1 and 2]', ['[Parent 1]', '[Parent 2]']],
    ['[Parents 1 to 2]', ['[Parent 1]', '[Parent 2]']],
    ['[Parent 1 & 2]', ['[Parent 1]', '[Parent 2]']],
    ['[Parent 1 (mother)]', ['[Parent 1]']],
    ['[Student: Year 3]', ['[Student]']],
    ['[Student (Year 3)]', ['[Student]']],
    ['[Student – Year 3]', ['[Student]']],
    ['[Mr Parent 1]', ['[Parent 1]']],
    ['[the Student’s teacher]', ['[Student]']],
    ['[Student and Teacher 4]', ['[Student]']],
    ['[Student and family]', ['[Student]']],
    ['[Student and phone]', ['[Student]']],
    ['[Student](https://example.org)', ['[Student]']],
    ['[see the Student notes]', ['[Student]']],
    ['[both parents]', []],
    ['[Parent 1a]', []],
    ['[Teacher 3 (maths)]', []],
  ])('%j', (reply, present) => {
    const r = run(`Then ${reply} came.`);
    expect(r.text).toBe(`Then ${reply} came.`);
    expect(reported(r)).toEqual([reply.replace(/\]\(.*$/, ']')]);
    expect(r.checkThese[0].excerpts[0]).toContain('Then [');
    expect(r.unusedLabels).toEqual([...KEY.keys()].filter((l) => !present.includes(l)));
    expect(r.unknownLabels).toEqual([]);
  });

  it('counts repeats once in the list', () => {
    const r = run('[Parent 1 (mother)] '.repeat(5));
    expect(r.checkThese).toHaveLength(1);
    expect(r.checkThese[0].count).toBe(5);
    expect(r.checkThese[0].excerpts).toHaveLength(3);
  });

  it('keeps labels from another key apart from these', () => {
    const r = run('[Parent 10] [Student 4] [Teacher and Carer]');
    expect(r.unknownLabels).toEqual(['[Parent 10]', '[Student 4]', '[Teacher and Carer]']);
    expect(r.checkThese).toEqual([]);
  });

  it('leaves ordinary brackets and link lists out of it', () => {
    const r = run('[Introduction](#intro) [x] [1] [sic] [our guide](https://example.org)');
    expect([r.checkThese, r.unknownLabels]).toEqual([[], []]);
  });

  it('does not call a label absent when it is only there without brackets', () => {
    const r = run('Ask Parent\n1 now, and _Parent 2_ later.');
    expect(r.looseMentions.map((m) => m.label)).toEqual(['[Parent 1]', '[Parent 2]']);
    expect(r.unusedLabels).toEqual(['[Student]', '[Family member]']);
  });

  it('finds the label in a bracket that is never closed, or closed much later', () => {
    expect(run('[Parent 1 came.').looseMentions.map((m) => m.label)).toEqual(['[Parent 1]']);
    expect(run(`[Parent 1 came.\n\n${'Word '.repeat(200)}]`).looseMentions.map((m) => m.label)).toEqual(['[Parent 1]']);
  });

  it('stays quick on a megabyte of awkward input', () => {
    const started = Date.now();
    for (const t of ['[Student, x]'.repeat(90_000), '['.repeat(1e6), '[a'.repeat(5e5), '[\n'.repeat(5e5),
      `${' '.repeat(2000)}Student`.repeat(500), '\\'.repeat(1e6), `[${'Parent 1, '.repeat(1e5)}]`,
      `Parents ${'1, '.repeat(3e5)}`, '['.concat(' '.repeat(1e6))]) run(t);
    expect(Date.now() - started).toBeLessThan(15_000);
  }, 30_000);
});
