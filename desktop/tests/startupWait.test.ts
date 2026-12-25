import { describe, it, expect } from 'vitest';
// @ts-expect-error — plain CJS module, loaded directly by the Electron main process.
import { nextStartupStep, STARTUP_MAX_MS, STARTUP_TIMEOUT_MESSAGE } from '../electron/startupWait.cjs';

const step = (over = {}) =>
  nextStartupStep({ failure: null, quitting: false, elapsedMs: 0, ...over });

describe('nextStartupStep', () => {
  it('keeps waiting well past the old 30-second limit while the engine is alive', () => {
    expect(step({ elapsedMs: 31_000 })).toBe('wait');
    expect(step({ elapsedMs: 120_000 })).toBe('wait');
  });

  it('gives up in the end, after several minutes', () => {
    expect(STARTUP_MAX_MS).toBeGreaterThanOrEqual(3 * 60_000);
    expect(step({ elapsedMs: STARTUP_MAX_MS })).toBe('wait');
    expect(step({ elapsedMs: STARTUP_MAX_MS + 1 })).toBe('timeout');
  });

  it('reports a dead engine at once, however little time has passed', () => {
    expect(step({ failure: 'port in use' })).toBe('fail');
    expect(step({ failure: 'port in use', elapsedMs: STARTUP_MAX_MS + 1 })).toBe('fail');
  });

  it('stops quietly when the user closes the window during start-up', () => {
    expect(step({ quitting: true })).toBe('stop');
    expect(step({ quitting: true, failure: 'x', elapsedMs: STARTUP_MAX_MS + 1 })).toBe('stop');
  });

  it('has a timeout message in plain words', () => {
    expect(STARTUP_TIMEOUT_MESSAGE).toMatch(/too long to start/);
    expect(STARTUP_TIMEOUT_MESSAGE).not.toMatch(/backend/i);
  });
});
