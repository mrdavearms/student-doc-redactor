import { describe, it, expect } from 'vitest';
// @ts-expect-error — plain CJS module, loaded directly by the Electron main process.
import { createRunGuard, quitDialogOptions, choseToQuit } from '../electron/runGuard.cjs';

describe('createRunGuard', () => {
  it('lets the app close freely when nothing is running', () => {
    expect(createRunGuard().shouldAsk()).toBe(false);
  });

  it('asks while a run is in progress and stops asking when it ends', () => {
    const guard = createRunGuard();
    expect(guard.setRunInProgress(true)).toBe(true);
    expect(guard.shouldAsk()).toBe(true);
    expect(guard.setRunInProgress(false)).toBe(true);
    expect(guard.shouldAsk()).toBe(false);
  });

  it('refuses anything that is not a boolean and keeps the last good value', () => {
    const guard = createRunGuard();
    guard.setRunInProgress(true);
    for (const bad of [0, '', 'false', null, undefined, {}, []]) {
      expect(guard.setRunInProgress(bad)).toBe(false);
      expect(guard.shouldAsk()).toBe(true);
    }
    guard.setRunInProgress(false);
    for (const bad of [1, 'true', {}]) {
      expect(guard.setRunInProgress(bad)).toBe(false);
      expect(guard.shouldAsk()).toBe(false);
    }
  });

  it('does not ask a second time once the user has said quit anyway', () => {
    const guard = createRunGuard();
    guard.setRunInProgress(true);
    guard.confirmQuit();
    expect(guard.shouldAsk()).toBe(false);
  });

  it('forgets the run when the page or the engine is gone', () => {
    const guard = createRunGuard();
    guard.setRunInProgress(true);
    guard.reset();
    expect(guard.shouldAsk()).toBe(false);
  });
});

describe('the question', () => {
  const options = quitDialogOptions();

  it('says what is happening and what quitting does', () => {
    expect(options.message).toBe('A document is still being processed. Quit anyway?');
    expect(options.detail).toMatch(/not be finished/);
  });

  it('makes staying the default and the Escape answer', () => {
    expect(options.buttons[options.defaultId]).toBe('Keep working');
    expect(options.cancelId).toBe(options.defaultId);
    expect(choseToQuit(options.cancelId)).toBe(false);
    expect(choseToQuit(options.buttons.indexOf('Quit anyway'))).toBe(true);
  });
});
