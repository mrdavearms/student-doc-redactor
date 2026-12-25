import { describe, it, expect } from 'vitest';
import { parseKeyFile, keyFromEntries, restoreNames } from '../src/lib/restoreNames';

// Copied verbatim from a key written by DeidentificationService._write_key_file
// on synthetic names (only the date line is fixed).
const REAL_KEY = `DO NOT UPLOAD THIS FILE
======================================================================
This file turns the labels in the de-identified documents back into
real names. Keep it private. Never upload it, paste it into an AI
tool, or store it with the de-identified copies.

Created: 2026-12-25 10:00:00

LABEL  ->  REAL NAME
----------------------------------------------------------------------
[Student]             ->  Mei Li
[Parent 1]            ->  Grace Young
[Parent 2]            ->  Daniel Li
[Family member]       ->  Zachary Quillfeather
[Organisation]        ->  Banksia Family Clinic
[Speech pathologist]  ->  Priya Raman

NAMES SHARED BY MORE THAN ONE PERSON
----------------------------------------------------------------------
Where a name on its own could mean more than one person, this is
how it was labelled. Worth checking if the AI's reading looks odd.

- "li" is shared by "Mei Li" [Student], "Daniel Li" [Parent 2] — on its own it was labelled [Family name].

WHICH FILE CAME FROM WHICH
----------------------------------------------------------------------
Mei Li report.pdf  ->  report.txt

END OF KEY`;

function keyOf(text: string) {
  const r = parseKeyFile(text);
  if (!r.ok) throw new Error(`not a key: ${r.reason}`);
  return r.key;
}

const key = () => keyOf(REAL_KEY);
const restore = (reply: string) => restoreNames(reply, key());

describe('parseKeyFile', () => {
  it('reads the label table and nothing else', () => {
    expect([...key()]).toEqual([
      ['[Student]', 'Mei Li'],
      ['[Parent 1]', 'Grace Young'],
      ['[Parent 2]', 'Daniel Li'],
      ['[Family member]', 'Zachary Quillfeather'],
      ['[Organisation]', 'Banksia Family Clinic'],
      ['[Speech pathologist]', 'Priya Raman'],
    ]);
  });

  it('copes with Windows line endings, a byte-order mark and trailing spaces', () => {
    const messy = '\uFEFF' + REAL_KEY.split('\n').map((l) => `${l}   `).join('\r\n');
    expect([...keyOf(messy)]).toEqual([...key()]);
  });

  it('reads the key copied from the pasted-text screen', () => {
    const copied = '[Student] = Mei Li\n[Parent 1] = Grace Young\n\n"li" is shared by "Mei Li" [Student] — on its own it was labelled [Family name].';
    expect([...keyOf(copied)]).toEqual([['[Student]', 'Mei Li'], ['[Parent 1]', 'Grace Young']]);
  });

  it('drops a label that is given two different names rather than guessing', () => {
    const r = parseKeyFile('[Student] = Mei Li\n[Student] = Grace Young\n[Parent] = Daniel Li');
    expect(r.ok && [...r.key]).toEqual([['[Parent]', 'Daniel Li']]);
    expect(r.ok && r.conflicts).toEqual(['[Student]']);
  });

  it('says why something is not a name key', () => {
    expect(parseKeyFile('')).toEqual({ ok: false, reason: 'empty' });
    expect(parseKeyFile('  \n ')).toEqual({ ok: false, reason: 'empty' });
    expect(parseKeyFile('Dear Mei,\nSee you Tuesday.')).toEqual({ ok: false, reason: 'not_a_key' });
    expect(parseKeyFile('[Student] is in Year 3. [Student] likes maths.')).toEqual({ ok: false, reason: 'not_a_key' });
    expect(parseKeyFile('\u0000\u0001PK\u0003')).toEqual({ ok: false, reason: 'not_a_key' });
    expect(parseKeyFile('LABEL  ->  REAL NAME\n------\n\nEND OF KEY')).toEqual({ ok: false, reason: 'no_names' });
  });
});

describe('parseKeyFile: a damaged key', () => {
  const read = (text: string) => {
    const r = parseKeyFile(text);
    return r.ok ? { key: [...r.key], skipped: r.skippedLines } : r.reason;
  };
  const H = 'LABEL  ->  REAL NAME\n------\n';

  it('has nothing to report for a whole key, saved or copied', () => {
    expect(read(REAL_KEY)).toMatchObject({ skipped: [] });
    // "Copy key" puts the notes straight after the names.
    expect(read('[Student] = Mei Li\n[Parent 2] = Daniel Li\n"li" is shared by "Mei Li" [Student], "Daniel Li" [Parent 2] — on its own it was labelled [Family name].'))
      .toMatchObject({ skipped: [] });
  });

  it('keeps reading past a missing name and says which line', () => {
    expect(read(`${H}[Student]  ->  Mei Li\n[Parent 1]  ->  \n[Parent 2]  ->  Daniel Li\n\nWHICH FILE CAME FROM WHICH\n-----\na.pdf  ->  b.txt\n\nEND OF KEY`))
      .toEqual({ key: [['[Student]', 'Mei Li'], ['[Parent 2]', 'Daniel Li']], skipped: [4] });
  });

  it('keeps reading past a name split over two lines', () => {
    const damaged = '[Student]  ->  Mei\nLi\n[Parent 2]  ->  Daniel Li';
    expect(read(H + damaged)).toEqual({ key: [['[Student]', 'Mei'], ['[Parent 2]', 'Daniel Li']], skipped: [4] });
    expect(read(damaged)).toEqual({ key: [['[Student]', 'Mei'], ['[Parent 2]', 'Daniel Li']], skipped: [2] });
    expect(read('[Student] = Mei Li\n[Parent 2] = Daniel\nLi')).toMatchObject({ skipped: [3] });
  });

  it('stops at the next section, and never reads a file list as names', () => {
    const files = 'WHICH FILE CAME FROM WHICH\n------\n[draft]  ->  c.txt\n\nEND OF KEY';
    expect(read(`${H}[Student]  ->  Mei Li\n\n${files}`)).toEqual({ key: [['[Student]', 'Mei Li']], skipped: [] });
    expect(read(`[Student]  ->  Mei Li\n\n${files}`)).toEqual({ key: [['[Student]', 'Mei Li']], skipped: [] });
    expect(read(`${H}[Student]  ->  Mei Li\n\nA NEWER SECTION\n------\n[x]  ->  y`)).toEqual({ key: [['[Student]', 'Mei Li']], skipped: [] });
  });
});

describe('keyFromEntries', () => {
  it('turns the pasted-text key entries into label to name', () => {
    const r = keyFromEntries([{ label: '[Student]', real_name: 'Mei Li' }]);
    expect(r.ok && [...r.key]).toEqual([['[Student]', 'Mei Li']]);
  });

  it('reports an empty list as a key with no names', () => {
    expect(keyFromEntries([])).toEqual({ ok: false, reason: 'no_names' });
  });
});

describe('restoreNames: replacing', () => {
  it('turns labels back into names and counts them', () => {
    const r = restore('[Student] works well with [Parent 1]. [Student] is kind.');
    expect(r.text).toBe('Mei Li works well with Grace Young. Mei Li is kind.');
    expect(r.replaced).toEqual([
      { label: '[Student]', name: 'Mei Li', count: 2 },
      { label: '[Parent 1]', name: 'Grace Young', count: 1 },
    ]);
  });

  it('tolerates case and spacing', () => {
    expect(restore('[student] [ STUDENT ] [Parent  1] [parent1] [Parent\u00a01]').text)
      .toBe('Mei Li Mei Li Grace Young Grace Young Grace Young');
  });

  it('handles the forms AI tools produce', () => {
    expect(restore('**[Student]** \\[Student\\] ［Student］ 【Student】 〔Student〕 ⟦Student⟧ [**Student**]').text)
      .toBe('**Mei Li** Mei Li Mei Li Mei Li Mei Li Mei Li Mei Li');
  });

  it('keeps possessives', () => {
    expect(restore("[Student]'s bag, [Parent 1]’s note, [Parent 2's] car").text)
      .toBe("Mei Li's bag, Grace Young’s note, Daniel Li's car");
  });

  it('never reads [Parent 10] as [Parent 1]', () => {
    const k = keyOf('[Parent 1] = Grace Young\n[Parent 10] = Daniel Li');
    expect(restoreNames('[Parent 10] then [Parent 1]', k).text).toBe('Daniel Li then Grace Young');
    const r = restoreNames('[Parent 10]', keyOf('[Parent 1] = Grace Young'));
    expect(r.text).toBe('[Parent 10]');
    expect(r.unknownLabels).toEqual(['[Parent 10]']);
  });

  it('puts a name containing $ in literally', () => {
    expect(restoreNames('[Student]', keyOf('[Student] = A$&B')).text).toBe('A$&B');
  });

  it('leaves Markdown links, citations and other brackets alone', () => {
    const reply = '[the guide](https://example.org) [Student](https://example.org) [1] [x] [sic] [see the Student notes]';
    const r = restore(reply);
    expect(r.text).toBe(reply);
    expect(r.unknownLabels).toEqual([]);
  });
});

describe('restoreNames: reporting', () => {
  it('lists labels the key does not hold, once each', () => {
    const r = restore('[Teacher 3] met [Teacher 3], [Carer] and [Student and Parent 1].');
    // Two of the key's own labels in one bracket are both put back.
    expect(r.text).toBe('[Teacher 3] met [Teacher 3], [Carer] and Mei Li and Grace Young.');
    expect(r.unknownLabels).toEqual(['[Teacher 3]', '[Carer]']);
  });

  it('lists key labels the answer never used', () => {
    expect(restore('[Student] only.').unusedLabels).toEqual([
      '[Parent 1]', '[Parent 2]', '[Family member]', '[Organisation]', '[Speech pathologist]',
    ]);
  });

  it('reports labels written without brackets and does not replace them', () => {
    const reply = 'Parent 1 said the Student was tired. Student support is planned. a student waved.';
    const r = restore(reply);
    expect(r.text).toBe(reply);
    expect(r.looseMentions.map((m) => [m.label, m.count])).toEqual([['[Student]', 1], ['[Parent 1]', 1]]);
    expect(r.looseMentions[0].excerpts[0]).toContain('the Student was tired');
  });

  it('does not report bracketed labels, or Parent 10 as Parent 1, as loose', () => {
    expect(restore('[Student] and Parent 10 and [Parent 1].').looseMentions).toEqual([]);
  });

  it('leaves labels that stand for many values, and names them', () => {
    const reply = '[phone] [Email] [address] [date of birth] [student number] [student ID] [Family name] [name] [redacted] [organisation] [date] [location]';
    const r = restore(reply);
    expect(r.text).toBe(reply);
    expect(r.unknownLabels).toEqual([]);
    expect(r.irreversibleLabels).toEqual([
      '[phone]', '[Email]', '[address]', '[date of birth]', '[student number]', '[student ID]',
      '[Family name]', '[name]', '[redacted]', '[organisation]', '[date]', '[location]',
    ]);
  });

  it('still restores the key’s own [Organisation]', () => {
    expect(restore('[Organisation] [ORGANISATION]').text).toBe('Banksia Family Clinic Banksia Family Clinic');
  });
});

describe('restoreNames: odd input', () => {
  it('copes with an empty answer and an empty key', () => {
    expect(restore('').text).toBe('');
    const r = restoreNames('[Student]', new Map());
    expect(r.text).toBe('[Student]');
    expect(r.unknownLabels).toEqual(['[Student]']);
  });

  it('handles a megabyte of text without stalling', () => {
    const reply = '[Student] and Parent 1 [ [ \\[ **x** '.repeat(30_000) + '['.repeat(100_000);
    const started = Date.now();
    const r = restore(reply);
    expect(r.replaced[0].count).toBe(30_000);
    expect(r.looseMentions[0].count).toBe(30_000);
    expect(r.looseMentions[0].excerpts.length).toBeLessThanOrEqual(3);
    expect(Date.now() - started).toBeLessThan(15_000);
  });
});
