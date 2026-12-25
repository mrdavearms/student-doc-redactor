/**
 * Hands a downloaded macOS update to the script that installs it, at most once.
 *
 * Two routes lead here, "Restart & install" and an ordinary quit, and both have
 * waits in them, so they can overlap: two presses of the button, or Cmd+Q just
 * after one. Two scripts working on the same app could delete it. The update is
 * therefore taken, in one step and before anything is waited for, by whichever
 * call comes first.
 *
 * All the real work is injected, so this can be unit-tested (macSwap.test.ts).
 */

/**
 * @param {object} deps
 * @param deps.decide   (update, {relaunch}) → decideRestart()'s answer
 * @param deps.prepare  (paths, update) → resolves when the script may be started
 * @param deps.start    (paths, update, {relaunch}) → resolves once it is running
 * @param deps.refuse   (update, reason) → delete a copy that must not be installed
 * @param deps.log      (message)
 */
function createSwapLauncher({ decide, prepare, start, refuse, log }) {
  let pending = null; // staged and waiting
  let taken = null; // being checked, or already handed to the script
  let inFlight = null;

  const run = async (update, options) => {
    // The copy is still good: put it back so the user, or the next quit, can try again.
    const keep = (why, message) => {
      log(why);
      taken = null;
      pending = update;
      return { ok: false, message };
    };
    try {
      const decision = await decide(update, options);
      if (decision.action === 'abort') {
        await refuse(update, decision.reason);
        taken = null;
        return { ok: false, message: decision.message };
      }
      if (decision.action !== 'install') return keep(decision.reason, decision.message);
      await prepare(decision.paths, update);
      await start(decision.paths, update, options);
      return { ok: true };
    } catch (err) {
      // The code only: the message can hold a path.
      return keep(`the installer was not started (${err.code || err.name})`, 'The update could not be started.');
    }
  };

  const launch = (options) => {
    if (taken) return Promise.resolve({ ok: false, busy: true });
    if (!pending) {
      return Promise.resolve({ ok: false, message: 'The downloaded update is no longer available.' });
    }
    // Nothing may be awaited between the check above and these two lines.
    taken = pending;
    pending = null;
    inFlight = run(taken, options).finally(() => { inFlight = null; });
    return inFlight;
  };

  return {
    launch,
    setPending(update) { pending = update; },
    pending: () => pending,
    /** Version of the copy on disk that nothing else may delete, or null. */
    version: () => (taken || pending || { version: null }).version,
    /** Is an install being checked, or already handed over? */
    installing: () => !!taken,
    /** Is there anything to finish before the app may exit? */
    hasWork: () => !!(pending || inFlight),
    /** Install as the app closes. Bounded, so it can never stop the app from closing. */
    async installOnQuit({ allowed, timeoutMs }) {
      const work = inFlight || (pending && allowed(pending) ? launch({ relaunch: false }) : null);
      if (!work) return;
      let timer;
      const limit = new Promise((resolve) => { timer = setTimeout(resolve, timeoutMs); });
      await Promise.race([work, limit]);
      clearTimeout(timer);
    },
  };
}

module.exports = { createSwapLauncher };
