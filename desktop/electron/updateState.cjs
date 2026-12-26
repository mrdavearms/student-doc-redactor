/**
 * What the macOS updater remembers between launches.
 *
 * An install that fails used to be forgotten as soon as it was reported, so the
 * same ~568 MB release was downloaded again, and failed again, about every
 * second time the app was opened. The failed version is now kept in a small
 * file: it is not installed at quit again and not downloaded again in the
 * background. "Restart & install" can still try it, and a newer release clears
 * it. See updateState.test.ts.
 *
 * State: {
 *   attempt?: { version, appPath }  an install handed to the swap script, not
 *                                   yet known to have worked. appPath is also
 *                                   where recoverMissingApp() looks.
 *   failedVersion?: string
 * }
 */
const fs = require('fs');
const { isNewerVersion } = require('./macUpdate.cjs');

const STATE_NAME = 'update-state.json';

/** The saved state. Anything missing, damaged or of the wrong type is left out. */
function readState(file) {
  let saved;
  try {
    saved = JSON.parse(fs.readFileSync(file, 'utf8'));
  } catch {
    return {};
  }
  const state = {};
  const { attempt, failedVersion } = saved || {};
  if (attempt && typeof attempt.version === 'string' && typeof attempt.appPath === 'string') {
    state.attempt = { version: attempt.version, appPath: attempt.appPath };
  }
  if (typeof failedVersion === 'string') state.failedVersion = failedVersion;
  return state;
}

/** Save by writing beside the file and renaming, so a crash cannot leave half of it. */
function writeState(file, state) {
  const temp = `${file}.tmp`;
  fs.writeFileSync(temp, JSON.stringify(state), { mode: 0o600 });
  fs.renameSync(temp, file);
}

/** Must this version be left alone unless the user asks for it? */
function isBlocked(state, version) {
  return !!state.failedVersion && !isNewerVersion(version, state.failedVersion);
}

/**
 * Work out at launch how the last install went. `failure` is what the swap
 * script wrote, or null. The version now running is the better evidence.
 * @returns {{state: object, failure: string | null}} what to save, and what to tell the user
 */
function settleAttempt({ attempt, failedVersion }, { currentVersion, failure }) {
  const reached = (version) => !isNewerVersion(version, currentVersion);
  if (attempt && reached(attempt.version)) return { state: {}, failure: null };
  const failed = failure && attempt ? attempt.version : failedVersion;
  return { state: failed && !reached(failed) ? { failedVersion: failed } : {}, failure };
}

/**
 * What to do about a release that is newer than this app.
 * @param {string | null} args.staged  version of the copy on disk, if any
 * @param {boolean} args.installing    that copy is being installed right now
 * @returns {'ready' | 'downloading' | 'download' | 'manual'}
 */
function decideOffer({ offered, staged, installing, downloading, state }) {
  // A copy already here is normally kept even when a newer release appears:
  // downloading deletes it first, so a dropped connection would lose a good
  // update. The newer release is picked up after this one is installed. A copy
  // that has already failed to install is not worth keeping for that.
  const worthKeeping = staged && (!isBlocked(state, staged) || isBlocked(state, offered));
  if (installing || worthKeeping) return 'ready';
  if (downloading) return 'downloading';
  return isBlocked(state, offered) ? 'manual' : 'download';
}

/**
 * Tell the window when a download fails, and only then. A check that fails,
 * as it does with no internet, is not an update that failed. When the user
 * asked for the check, useUpdater says so itself.
 */
function reportDownloadErrors(updater, downloads, send) {
  let downloading = false;
  updater.on('update-available', () => { downloading = downloads; });
  updater.on('update-downloaded', () => { downloading = false; });
  updater.on('error', (err) => {
    console.error('Auto-updater error:', err.message);
    if (downloading) send('update-error', err.message);
    downloading = false;
  });
}

module.exports = {
  STATE_NAME, readState, writeState, isBlocked, settleAttempt, decideOffer, reportDownloadErrors,
};
