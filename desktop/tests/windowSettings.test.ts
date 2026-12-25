import { describe, it, expect } from 'vitest';
// @ts-expect-error — plain CJS module, loaded directly by the Electron main process.
import { windowPreferences } from '../electron/windowSettings.cjs';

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
