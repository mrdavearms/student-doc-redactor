import { describe, it, expect, beforeEach, afterEach } from 'vitest';
import { spawn, spawnSync } from 'child_process';
import fs from 'fs';
import os from 'os';
import path from 'path';
// @ts-expect-error — plain CJS module, loaded directly by the Electron main process.
import { backendTempEnv, claimRoot, createRoot, isLiveOwner, removeRoot, sweepStale } from '../electron/tempRoot.cjs';

let tmp: string;
beforeEach(() => {
  tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'rt-test-'));
});
afterEach(() => {
  try { fs.chmodSync(path.join(tmp, 'locked'), 0o700); } catch { /* none */ }
  fs.rmSync(tmp, { recursive: true, force: true });
});

describe('createRoot', () => {
  it('makes a private directory', () => {
    const root = createRoot(tmp);
    expect(path.dirname(root)).toBe(tmp);
    expect(path.basename(root).startsWith('redaction-tool-')).toBe(true);
    expect(fs.statSync(root).isDirectory()).toBe(true);
    if (process.platform !== 'win32') {
      expect(fs.statSync(root).mode & 0o077).toBe(0);
    }
  });
});

describe('sweepStale', () => {
  it('removes old roots and keeps the current one', () => {
    const old = createRoot(tmp);
    fs.writeFileSync(path.join(old, 'Billy Bob.pdf'), 'x');
    const keep = createRoot(tmp);
    const removed = sweepStale(tmp, keep);
    expect(removed).toEqual([old]);
    expect(fs.existsSync(old)).toBe(false);
    expect(fs.existsSync(keep)).toBe(true);
  });

  it('leaves redaction-tool-py-* folders alone (a manual uvicorn or pytest run)', () => {
    const py = path.join(tmp, 'redaction-tool-py-abc123');
    fs.mkdirSync(py);
    fs.writeFileSync(path.join(py, 'x.pdf'), 'x');
    const old = createRoot(tmp);
    const removed = sweepStale(tmp, undefined);
    expect(removed).toEqual([old]);
    expect(fs.existsSync(py)).toBe(true);
  });

  it('ignores a symlink named redaction-tool-x and leaves its target intact', () => {
    if (process.platform === 'win32') return;
    const target = fs.mkdtempSync(path.join(tmp, 'target-'));
    fs.writeFileSync(path.join(target, 'Joe Bloggs.pdf'), 'x');
    const link = path.join(tmp, 'redaction-tool-x');
    fs.symlinkSync(target, link);
    expect(sweepStale(tmp, '')).toEqual([]);
    expect(fs.existsSync(path.join(target, 'Joe Bloggs.pdf'))).toBe(true);
    expect(fs.lstatSync(link).isSymbolicLink()).toBe(true);
  });

  it('ignores unrelated folders', () => {
    const other = path.join(tmp, 'something-else');
    fs.mkdirSync(other);
    expect(sweepStale(tmp, '')).toEqual([]);
    expect(fs.existsSync(other)).toBe(true);
  });

  it('does not throw when the folder is missing', () => {
    expect(sweepStale(path.join(tmp, 'nope'), '')).toEqual([]);
  });
});

describe('removeRoot', () => {
  it('removes a root and its contents', () => {
    const root = createRoot(tmp);
    fs.writeFileSync(path.join(root, 'a.pdf'), 'x');
    expect(removeRoot(root)).toBe(true);
    expect(fs.existsSync(root)).toBe(false);
  });

  it('returns false and does not throw on an undeletable path', () => {
    if (process.platform === 'win32' || process.getuid?.() === 0) return;
    const locked = path.join(tmp, 'locked');
    const inner = path.join(locked, 'redaction-tool-a');
    fs.mkdirSync(inner, { recursive: true });
    fs.writeFileSync(path.join(inner, 'f'), 'x');
    fs.chmodSync(locked, 0o500);
    expect(removeRoot(inner)).toBe(false);
  });
});

describe('backendTempEnv', () => {
  it('points every temp variable at a private folder inside the root', () => {
    const root = createRoot(tmp);
    const env = backendTempEnv(root);
    expect(Object.keys(env).sort()).toEqual(['TEMP', 'TMP', 'TMPDIR']);
    const [dir] = new Set(Object.values(env)) as Set<string>;
    expect(new Set(Object.values(env)).size).toBe(1);
    expect(path.dirname(dir)).toBe(root);
    expect(fs.statSync(dir).isDirectory()).toBe(true);
    if (process.platform !== 'win32') expect(fs.statSync(dir).mode & 0o077).toBe(0);
  });

  it('is swept with the root after a crash', () => {
    const root = createRoot(tmp);
    fs.writeFileSync(path.join(backendTempEnv(root).TMPDIR, 'tess_abc.png'), 'x');
    expect(sweepStale(tmp, '')).toEqual([root]);
    expect(fs.existsSync(root)).toBe(false);
  });
});

describe('sweepStale and a folder another copy of the app is using', () => {
  // A development copy and an installed copy do not share the single-instance
  // lock, so one can start while the other is in the middle of a document.
  const HOUR = 60 * 60 * 1000;
  const age = (dir: string, ms: number) => {
    const then = new Date(Date.now() - ms);
    fs.utimesSync(dir, then, then);
  };
  const sweep = (isAlive: (pid: number) => boolean) =>
    sweepStale(tmp, '', { unownedMinAgeMs: HOUR, isAlive });

  it('keeps a folder whose owner is still running, however old', () => {
    const root = createRoot(tmp);
    claimRoot(root, 4242);
    age(root, 48 * HOUR);
    expect(sweep((pid) => pid === 4242)).toEqual([]);
    expect(fs.existsSync(root)).toBe(true);
  });

  it('removes the folder of a crashed run at the next launch (rule 66)', () => {
    const root = createRoot(tmp);
    claimRoot(root, 4242);
    fs.writeFileSync(path.join(root, 'Billy Bob.pdf'), 'x');
    expect(sweep(() => false)).toEqual([root]);
    expect(fs.existsSync(root)).toBe(false);
  });

  it('with no readable owner, removes an old folder and keeps a new one', () => {
    const fresh = createRoot(tmp);
    const old = createRoot(tmp);
    age(old, 2 * HOUR);
    const garbled = createRoot(tmp);
    fs.writeFileSync(path.join(garbled, 'owner.pid'), 'not a number');
    const garbledOld = createRoot(tmp);
    fs.writeFileSync(path.join(garbledOld, 'owner.pid'), '-1');
    age(garbledOld, 2 * HOUR);
    expect(sweep(() => true).sort()).toEqual([old, garbledOld].sort());
    expect(fs.existsSync(fresh)).toBe(true);
    expect(fs.existsSync(garbled)).toBe(true);
  });
});

describe('isLiveOwner', () => {
  it('is true for a running process and false for one that has gone', () => {
    const child = spawn(process.execPath, ['-e', 'setTimeout(() => {}, 30000)']);
    const now = Date.now();
    try {
      expect(isLiveOwner(child.pid, now, { bootedAt: 0, commandOf: () => null })).toBe(true);
    } finally {
      child.kill('SIGKILL');
    }
    const gone = spawnSync(process.execPath, ['-e', '']).pid;
    expect(isLiveOwner(gone, now, { bootedAt: 0, commandOf: () => null })).toBe(false);
  });

  it('is false when the number was handed on to something else', () => {
    const me = process.ppid;
    // Written before the computer last started.
    expect(isLiveOwner(me, 1000, { bootedAt: 2000, commandOf: () => null })).toBe(false);
    // Now an unrelated program.
    expect(isLiveOwner(me, 3000, { bootedAt: 2000, commandOf: () => '/usr/sbin/cupsd' })).toBe(false);
    expect(isLiveOwner(me, 3000, {
      bootedAt: 2000, commandOf: () => '/Applications/Redaction Tool.app/Contents/MacOS/Redaction Tool',
    })).toBe(true);
    expect(isLiveOwner(me, 3000, {
      bootedAt: 2000, commandOf: () => '/x/node_modules/electron/dist/Electron.app/Contents/MacOS/Electron',
    })).toBe(true);
    // This process has only just started, so an old folder is not its own.
    expect(isLiveOwner(process.pid, 3000, { bootedAt: 2000, commandOf: () => null })).toBe(false);
  });
});
