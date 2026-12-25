import { describe, it, expect } from 'vitest';
// @ts-expect-error — plain CJS module, loaded directly by the Electron main process.
import { createSwapLauncher } from '../electron/macSwap.cjs';

const update = { version: '1.10.0', appPath: '/Applications/Redaction Tool.app' };
const later = () => new Promise((r) => setTimeout(r, 5));

function setup(overrides: Record<string, unknown> = {}) {
  const calls: string[] = [];
  const launcher = createSwapLauncher({
    decide: async () => { calls.push('decide'); await later(); return { action: 'install', paths: {} }; },
    prepare: async () => { calls.push('prepare'); await later(); },
    start: async (_paths: unknown, u: { version: string }, { relaunch }: { relaunch: boolean }) => {
      calls.push(`start ${u.version} ${relaunch ? 'reopen' : 'stay closed'}`);
    },
    refuse: async (_u: unknown, reason: string) => { calls.push(`refuse: ${reason}`); },
    log: (m: string) => calls.push(`log: ${m}`),
    ...overrides,
  });
  launcher.setPending(update);
  return { launcher, calls };
}
const starts = (calls: string[]) => calls.filter((c) => c.startsWith('start'));

describe('createSwapLauncher', () => {
  it('checks, prepares, then starts the installer', async () => {
    const { launcher, calls } = setup();
    expect(await launcher.launch({ relaunch: true })).toEqual({ ok: true });
    expect(calls).toEqual(['decide', 'prepare', 'start 1.10.0 reopen']);
  });

  it('starts one installer however many times it is asked at once', async () => {
    const { launcher, calls } = setup();
    const results = await Promise.all([
      launcher.launch({ relaunch: true }),
      launcher.launch({ relaunch: true }),
      launcher.launch({ relaunch: false }),
    ]);
    expect(starts(calls)).toHaveLength(1);
    expect(results.filter((r) => r.ok)).toHaveLength(1);
    expect(results.filter((r) => r.busy)).toHaveLength(2);
    // And not another one afterwards: the first is waiting for this app to exit.
    expect(await launcher.launch({ relaunch: false })).toMatchObject({ ok: false, busy: true });
    expect(starts(calls)).toHaveLength(1);
  });

  it('is still busy with that version while it works, so no download deletes it', async () => {
    const { launcher } = setup();
    const p = launcher.launch({ relaunch: true });
    expect(launcher.version()).toBe('1.10.0');
    await p;
    expect(launcher.version()).toBe('1.10.0');
    expect(launcher.hasWork()).toBe(false); // nothing left to do before exiting
  });

  it('refuses a bad copy and does not offer it again', async () => {
    const { launcher, calls } = setup({
      decide: async () => ({ action: 'abort', message: 'No good.', reason: 'not newer' }),
    });
    expect(await launcher.launch({ relaunch: true })).toEqual({ ok: false, message: 'No good.' });
    expect(calls).toEqual(['refuse: not newer']);
    expect(launcher.version()).toBe(null);
  });

  it.each([
    ['could not be checked in time', { decide: async () => ({ action: 'later', message: 'm', reason: 'slow' }) }],
    ['could not be prepared', { prepare: async () => { throw new Error('locked'); } }],
    ['could not be started', { start: async () => { throw new Error('spawn'); } }],
  ])('keeps the copy for another try when it %s', async (_name, broken) => {
    const { launcher, calls } = setup(broken);
    expect((await launcher.launch({ relaunch: true })).ok).toBe(false);
    expect(launcher.version()).toBe('1.10.0');
    expect(launcher.hasWork()).toBe(true);
    expect(calls.some((c) => c.startsWith('log'))).toBe(true);
    expect(calls.some((c) => c.startsWith('refuse'))).toBe(false);
  });

  it('says so when there is nothing to install', async () => {
    const { launcher, calls } = setup();
    launcher.setPending(null);
    expect(await launcher.launch({ relaunch: true })).toMatchObject({ ok: false, message: expect.any(String) });
    expect(calls).toEqual([]);
  });
});

describe('installing as the app closes', () => {
  it('installs without reopening the app', async () => {
    const { launcher, calls } = setup();
    await launcher.installOnQuit({ allowed: () => true, timeoutMs: 1000 });
    expect(starts(calls)).toEqual(['start 1.10.0 stay closed']);
  });

  it('does nothing when it is not allowed or there is nothing to install', async () => {
    const { launcher, calls } = setup();
    await launcher.installOnQuit({ allowed: () => false, timeoutMs: 1000 });
    launcher.setPending(null);
    await launcher.installOnQuit({ allowed: () => true, timeoutMs: 1000 });
    expect(calls).toEqual([]);
  });

  it('waits for the button\'s install instead of starting a second one', async () => {
    const { launcher, calls } = setup();
    launcher.launch({ relaunch: true });
    expect(launcher.hasWork()).toBe(true);
    await launcher.installOnQuit({ allowed: () => true, timeoutMs: 1000 });
    expect(starts(calls)).toEqual(['start 1.10.0 reopen']);
  });

  it('never holds the app open past its time limit', async () => {
    const { launcher } = setup({ decide: () => new Promise(() => {}) });
    const began = Date.now();
    await launcher.installOnQuit({ allowed: () => true, timeoutMs: 30 });
    expect(Date.now() - began).toBeLessThan(1000);
  });
});
