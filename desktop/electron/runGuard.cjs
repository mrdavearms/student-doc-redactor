/**
 * Should closing the app ask first?
 *
 * Quitting stops the redaction engine, so a run in progress is cut off part
 * way through a folder. The renderer says when a run starts and ends
 * (`setRunInProgress` in preload.cjs); main.cjs asks this module whether to
 * show the question. Pure so it can be unit-tested (see runGuard.test.ts).
 */
function createRunGuard() {
  let running = false;
  let confirmed = false;
  return {
    /** Returns false, changing nothing, when the renderer sent a non-boolean. */
    setRunInProgress(value) {
      if (typeof value !== 'boolean') return false;
      // A new run is a new question, even if an earlier "Quit anyway" fell through.
      if (value && !running) confirmed = false;
      running = value;
      return true;
    },
    shouldAsk: () => running && !confirmed,
    /** The user chose to quit anyway: the quit that follows must not ask again. */
    confirmQuit() { confirmed = true; },
    /** The page reloaded or the engine died, so there is no run left to protect. */
    reset() { running = false; },
  };
}

/** A page that reloaded or crashed has lost its run, and cannot say so itself. */
function forgetRunWithPage(webContents, guard) {
  webContents.on('did-finish-load', () => guard.reset());
  webContents.on('render-process-gone', () => guard.reset());
}

const BUTTONS = ['Keep working', 'Quit anyway'];

function quitDialogOptions() {
  return {
    type: 'warning',
    title: 'Redaction Tool',
    message: 'A document is still being processed. Quit anyway?',
    detail: 'If you quit now, the documents not done yet will not be finished.',
    buttons: BUTTONS,
    defaultId: 0,
    cancelId: 0,
    noLink: true,
  };
}

const choseToQuit = (response) => BUTTONS[response] === 'Quit anyway';

module.exports = { createRunGuard, forgetRunWithPage, quitDialogOptions, choseToQuit };
