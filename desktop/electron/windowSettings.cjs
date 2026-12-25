/**
 * The page settings of the app's one window, pinned rather than left to
 * Electron's defaults (rule 83). Kept separate from main.cjs so they can be
 * unit-tested (see windowSettings.test.ts).
 *
 * `spellcheck: false` is a privacy setting, not a preference: on Windows,
 * Chromium's spellchecker downloads its dictionaries from a Google server the
 * first time a text box is used. main.cjs also switches it off on the session.
 */
function windowPreferences(preload) {
  return {
    preload,
    contextIsolation: true,
    nodeIntegration: false,
    sandbox: true,
    spellcheck: false,
  };
}

module.exports = { windowPreferences };
