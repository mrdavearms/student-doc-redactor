import { describe, it, expect, beforeEach, afterEach } from 'vitest';
import fs from 'fs';
import os from 'os';
import path from 'path';
// @ts-expect-error — plain CJS module, loaded directly by the Electron main process.
import { decideOffer, isBlocked, readState, settleAttempt, writeState } from '../electron/updateState.cjs';

const attempt = { version: '1.10.0', appPath: '/Applications/Redaction Tool.app' };

describe('settleAttempt, at launch', () => {
  it('remembers the version whose install failed', () => {
    const r = settleAttempt({ attempt }, { currentVersion: '1.9.7', failure: 'It did not work.' });
    expect(r).toEqual({ state: { failedVersion: '1.10.0' }, failure: 'It did not work.' });
  });

  it('still remembers it many launches later', () => {
    let state = { failedVersion: '1.10.0' };
    for (let i = 0; i < 5; i++) state = settleAttempt(state, { currentVersion: '1.9.7', failure: null }).state;
    expect(isBlocked(state, '1.10.0')).toBe(true);
  });

  it('forgets it once that version, or a later one, is running', () => {
    for (const currentVersion of ['1.10.0', '1.11.0']) {
      expect(settleAttempt({ failedVersion: '1.10.0' }, { currentVersion, failure: null }).state).toEqual({});
    }
  });

  it('believes the running version over a failure note', () => {
    // A second installer that found nothing left to do writes one of these.
    const r = settleAttempt({ attempt }, { currentVersion: '1.10.0', failure: 'It did not work.' });
    expect(r).toEqual({ state: {}, failure: null });
  });

  it('does not blame a version whose install was put off, not failed', () => {
    const r = settleAttempt({ attempt }, { currentVersion: '1.9.7', failure: null });
    expect(r).toEqual({ state: {}, failure: null });
  });
});

describe('isBlocked', () => {
  it('blocks the failed version and older ones, and clears for a newer one', () => {
    const state = { failedVersion: '1.10.0' };
    expect(isBlocked(state, '1.10.0')).toBe(true);
    expect(isBlocked(state, '1.9.9')).toBe(true);
    expect(isBlocked(state, '1.10.1')).toBe(false);
    expect(isBlocked({}, '1.10.0')).toBe(false);
  });
});

describe('decideOffer, when a release is found', () => {
  const nothing = { offered: '1.10.0', staged: null, downloading: false, state: {} };
  const failed = { failedVersion: '1.10.0' };

  it('downloads a release it does not have', () => {
    expect(decideOffer(nothing)).toBe('download');
  });
  it('does not start a second download', () => {
    expect(decideOffer({ ...nothing, downloading: true })).toBe('downloading');
  });
  it('offers the copy it already has', () => {
    expect(decideOffer({ ...nothing, staged: '1.10.0' })).toBe('ready');
  });
  it('keeps a good copy rather than risk it for a newer one', () => {
    expect(decideOffer({ ...nothing, offered: '1.11.0', staged: '1.10.0' })).toBe('ready');
  });
  it('never downloads a failed version again by itself: the user gets the download link', () => {
    expect(decideOffer({ ...nothing, state: failed })).toBe('manual');
  });
  it('still lets the user press "Restart & install" for a failed version that is on disk', () => {
    expect(decideOffer({ ...nothing, staged: '1.10.0', state: failed })).toBe('ready');
  });
  it('replaces a copy that failed when a newer release arrives', () => {
    expect(decideOffer({ ...nothing, offered: '1.10.1', staged: '1.10.0', state: failed })).toBe('download');
  });
  it('never replaces a copy that is being installed', () => {
    expect(decideOffer({ ...nothing, offered: '1.10.1', staged: '1.10.0', state: failed, installing: true })).toBe('ready');
  });
});

describe('the state file', () => {
  let dir: string;
  let file: string;
  beforeEach(() => {
    dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rt-state-'));
    file = path.join(dir, 'update-state.json');
  });
  afterEach(() => fs.rmSync(dir, { recursive: true, force: true }));

  it('comes back as it was written, leaving no other file behind', () => {
    writeState(file, { attempt, failedVersion: '1.9.8' });
    writeState(file, { attempt });
    expect(readState(file)).toEqual({ attempt });
    expect(fs.readdirSync(dir)).toEqual(['update-state.json']);
  });

  it('is empty when missing, damaged or the wrong shape', () => {
    expect(readState(file)).toEqual({});
    for (const text of ['', '{not json', 'null', '[1]', '"x"', '{"failedVersion":7,"attempt":"x"}', '{"attempt":{"version":"1.0.0"}}']) {
      fs.writeFileSync(file, text);
      expect(readState(file)).toEqual({});
    }
  });
});
