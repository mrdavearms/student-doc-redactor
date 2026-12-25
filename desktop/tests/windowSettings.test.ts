import { describe, it, expect } from 'vitest';
import { readFileSync } from 'fs';
import { resolve } from 'path';
// @ts-expect-error — plain CJS module, loaded directly by the Electron main process.
import { windowPreferences, turnOffSpellchecker } from '../electron/windowSettings.cjs';

describe('windowPreferences', () => {
  it('switches the spellchecker off, because on Windows it downloads dictionaries', () => {
    expect(windowPreferences('/app/preload.cjs').spellcheck).toBe(false);
  });

  it('keeps the page sandboxed and away from Node (rule 83)', () => {
    expect(windowPreferences('/app/preload.cjs')).toMatchObject({
      preload: '/app/preload.cjs',
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    });
  });
});

describe('turnOffSpellchecker', () => {
  it('switches it off, and leaves nothing for it to download', () => {
    const calls: unknown[][] = [];
    turnOffSpellchecker({
      setSpellCheckerEnabled: (v: boolean) => calls.push(['enabled', v]),
      setSpellCheckerDictionaryDownloadURL: (v: string) => calls.push(['url', v]),
      setSpellCheckerLanguages: (v: string[]) => calls.push(['languages', v]),
    });
    expect(calls[0]).toEqual(['enabled', false]);
    expect(calls).toContainEqual(['languages', []]);
    const url = calls.find(([name]) => name === 'url')?.[1] as string;
    expect(new URL(url).hostname).toBe('127.0.0.1');
  });

  it('still switches it off when a later setting is refused', () => {
    let enabled = true;
    const refuse = () => { throw new Error('not supported'); };
    turnOffSpellchecker({
      setSpellCheckerEnabled: (v: boolean) => { enabled = v; },
      setSpellCheckerDictionaryDownloadURL: refuse,
      setSpellCheckerLanguages: refuse,
    });
    expect(enabled).toBe(false);
  });

  it('runs before the window is made, so no page ever starts with it on', () => {
    const main = readFileSync(resolve(__dirname, '../electron/main.cjs'), 'utf8');
    const off = main.indexOf('turnOffSpellchecker(session.defaultSession)');
    expect(off).toBeGreaterThan(-1);
    expect(off).toBeLessThan(main.indexOf('new BrowserWindow('));
  });
});
