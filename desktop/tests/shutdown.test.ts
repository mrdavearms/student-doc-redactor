import { describe, it, expect } from 'vitest';
import { readFileSync } from 'fs';
import { resolve } from 'path';
// @ts-expect-error — plain CJS module, loaded directly by the Electron main process.
import { createShutdown, EXIT_FALLBACK_MS } from '../electron/shutdown.cjs';

const tick = () => new Promise((r) => setTimeout(r, 0));

/** A stand-in app: quit() emits before-quit, as Electron's does. */
function fakeApp(overrides: Record<string, unknown> = {}) {
  const log: string[] = [];
  const timers: { fn: () => void; ms: number }[] = [];
  const state = { quitting: false, ask: false, work: true };
  let release = () => {};
  const backendGone = new Promise<void>((r) => { release = r; });

  const emit = () => {
    let prevented = false;
    handler({ preventDefault: () => { prevented = true; } });
    log.push(prevented ? 'held' : 'exits');
    return prevented;
  };
  const handler = createShutdown({
    isQuitting: () => state.quitting,
    shouldAsk: () => state.ask,
    ask: () => log.push('ask'),
    onQuitting: () => { state.quitting = true; },
    hasWork: () => state.work,
    stopBackend: async () => { log.push('stopping'); await backendGone; log.push('stopped, folder deleted'); },
    installUpdate: async () => { log.push('install'); },
    quit: () => { log.push('quit'); emit(); },
    forceExit: () => log.push('forced'),
    log: (m: string) => log.push(`log:${m}`),
    setTimer: (fn: () => void, ms: number) => { timers.push({ fn, ms }); },
    ...overrides,
  });
  return { emit, log, timers, state, release };
}

describe('createShutdown', () => {
  it('stops the engine, then installs the update, then quits', async () => {
    const a = fakeApp();
    expect(a.emit()).toBe(true);
    a.release();
    await tick();
    expect(a.log).toEqual([
      'stopping', 'held', 'stopped, folder deleted', 'install', 'quit', 'exits',
    ]);
  });

  it('does the work once, however often the user presses quit', async () => {
    const a = fakeApp();
    a.emit(); a.emit(); a.emit();
    a.release();
    await tick();
    expect(a.log.filter((l) => l === 'stopping')).toHaveLength(1);
    expect(a.log.filter((l) => l === 'install')).toHaveLength(1);
    expect(a.log.filter((l) => l === 'quit')).toHaveLength(1);
  });

  it('forces the exit only after the engine has stopped and its folder is deleted (rule 66)', async () => {
    const a = fakeApp();
    a.emit();
    await tick();
    expect(a.timers).toEqual([]); // engine still stopping: nothing may cut it short
    a.release();
    await tick();
    expect(a.timers).toHaveLength(1);
    expect(a.timers[0].ms).toBe(EXIT_FALLBACK_MS);
    a.timers[0].fn();
    expect(a.log.indexOf('forced')).toBeGreaterThan(a.log.indexOf('stopped, folder deleted'));
  });

  it('starts no exit timer when the user is asked, so choosing to stay is safe', async () => {
    const a = fakeApp();
    a.state.ask = true;
    expect(a.emit()).toBe(true);
    await tick();
    expect(a.log).toEqual(['ask', 'held']);
    expect(a.timers).toEqual([]);
    expect(a.state.quitting).toBe(false);
    // Agreeing later goes through the whole sequence.
    a.state.ask = false;
    a.emit();
    a.release();
    await tick();
    expect(a.log).toContain('install');
  });

  it('does not ask again once the app is already closing', () => {
    const a = fakeApp();
    a.state.ask = true;
    a.state.quitting = true;
    a.emit();
    expect(a.log).not.toContain('ask');
  });

  it('exits straight away, still with the fallback, when there is nothing to stop', () => {
    const a = fakeApp();
    a.state.work = false;
    expect(a.emit()).toBe(false);
    expect(a.log).toEqual(['exits']);
    expect(a.timers).toHaveLength(1);
  });

  it('still quits when stopping the engine or installing goes wrong', async () => {
    const a = fakeApp({ installUpdate: async () => { throw new Error('boom'); } });
    a.emit();
    a.release();
    await tick();
    expect(a.log).toContain('log:boom');
    expect(a.log.slice(-2)).toEqual(['quit', 'exits']);

    const b = fakeApp({ stopBackend: () => { throw new Error('bang'); } });
    b.emit();
    await tick();
    expect(b.log).toContain('log:bang');
    expect(b.log.slice(-2)).toEqual(['quit', 'exits']);
  });
});

describe('main.cjs', () => {
  const main = readFileSync(resolve(__dirname, '../electron/main.cjs'), 'utf8');
  it('uses the tested sequence and nothing else for before-quit', () => {
    expect(main.match(/'before-quit'/g)).toHaveLength(1);
    expect(main).toMatch(/app\.on\('before-quit', createShutdown\(\{/);
  });
});
