/**
 * What to do on each check while the redaction engine is starting.
 *
 * The app used to quit after a fixed 30 seconds even when the engine was alive
 * and still loading, which a slow school laptop (or an antivirus scan of a
 * freshly installed copy) can exceed. The window is now open from the start,
 * so there is no reason to give up while the engine process is running. The
 * upper limit is only there so a hung engine is reported in the end.
 *
 * Whether the engine that answered is OURS is decided elsewhere
 * (backendIdentity.cjs) and is not affected by how long we wait.
 */

const STARTUP_MAX_MS = 5 * 60 * 1000;

const STARTUP_TIMEOUT_MESSAGE =
  'The redaction engine is taking too long to start.\n\n' +
  'Restart your computer and try again.';

/**
 * @param {object} args
 * @param {string | null} args.failure  why our engine process ended, if it did
 * @param {boolean} args.quitting       the user closed the app while it was starting
 * @param {number} args.elapsedMs       time since the engine was started
 * @returns {'stop' | 'fail' | 'timeout' | 'wait'}
 */
function nextStartupStep({ failure, quitting, elapsedMs }) {
  if (quitting) return 'stop';
  if (failure) return 'fail';
  if (elapsedMs > STARTUP_MAX_MS) return 'timeout';
  return 'wait';
}

module.exports = { nextStartupStep, STARTUP_MAX_MS, STARTUP_TIMEOUT_MESSAGE };
