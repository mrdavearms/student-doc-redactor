import { describe, it, expect, afterEach } from 'vitest';
import { createRequire } from 'module';
import Module from 'module';
import fs from 'fs';

const require = createRequire(import.meta.url);
const FILE = require.resolve('../electron/macUpdateInstaller.cjs');
type Loader = { _load: (name: string, ...rest: unknown[]) => unknown };
const loader = Module as unknown as Loader;
const realLoad = loader._load;

/** Load the installer as Electron would, with its unpatched 'original-fs' on offer. */
function loadInElectron(rm: (dir: string, options: unknown) => Promise<void>) {
  loader._load = (name, ...rest) => (name === 'original-fs'
    ? { ...fs, promises: { ...fs.promises, rm } }
    : realLoad(name, ...rest));
  delete require.cache[FILE];
  return require(FILE);
}

afterEach(() => {
  loader._load = realLoad;
  delete require.cache[FILE];
});

// Electron's own fs treats app.asar as a folder, so deleting a tree that holds
// a packaged app fails, and the refused copy stayed on disk.
describe('cleanStagingDir inside Electron', () => {
  it('deletes with the unpatched file functions', async () => {
    const deleted: string[] = [];
    const installer = loadInElectron(async (dir) => { deleted.push(dir); });
    expect(await installer.cleanStagingDir('/Apps/Redaction Tool.app')).toBe(true);
    expect(deleted).toEqual(['/Apps/.redaction-tool-update']);
  });

  it('says so when the folder could not be deleted', async () => {
    const installer = loadInElectron(async () => { throw new Error('ENOTDIR'); });
    expect(await installer.cleanStagingDir('/Apps/Redaction Tool.app')).toBe(false);
  });
});
