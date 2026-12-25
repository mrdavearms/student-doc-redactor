/**
 * What happens, in what order, when the app is asked to close.
 *
 * 1. While a document is being processed, ask first. Nothing has been stopped
 *    and no timer is running, so "Keep working" really does carry on.
 * 2. Stop the engine and delete its folder of unredacted copies (rule 66).
 * 3. Hand a downloaded macOS update to its installer.
 * 4. Quit, and force the exit if that does not finish.
 *
 * Step 4's timer starts only once 2 and 3 are over, so it can never cut them
 * short. It matters on macOS: the installer waits for this process to go, and
 * gives up on the update if a window that will not close keeps it alive.
 *
 * Kept separate from main.cjs so it can be unit-tested (see shutdown.test.ts).
 */

const EXIT_FALLBACK_MS = 5000;

/** @returns the handler for Electron's 'before-quit' event. */
function createShutdown({
  isQuitting, shouldAsk, ask, onQuitting, hasWork,
  stopBackend, installUpdate, quit, forceExit, log, setTimer = setTimeout,
}) {
  let state = 'open'; // → 'closing' → 'done'
  let exitTimer = false;

  const forceExitSoon = () => {
    if (exitTimer) return;
    exitTimer = true;
    setTimer(forceExit, EXIT_FALLBACK_MS);
  };

  const close = async () => {
    try {
      await stopBackend();
      await installUpdate();
    } catch (err) {
      log(err.message);
    }
    // Never quit from inside the event that was just held back.
    await null;
    state = 'done';
    forceExitSoon();
    quit();
  };

  return (event) => {
    if (!isQuitting() && shouldAsk()) {
      event.preventDefault();
      ask();
      return;
    }
    onQuitting();
    if (state === 'open' && !hasWork()) state = 'done';
    if (state === 'done') {
      forceExitSoon();
      return;
    }
    event.preventDefault();
    if (state === 'closing') return; // it quits when it is done
    state = 'closing';
    close();
  };
}

module.exports = { createShutdown, EXIT_FALLBACK_MS };
