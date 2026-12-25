/**
 * The page settings of the app's one window, pinned rather than left to
 * Electron's defaults (rule 83). Kept separate from main.cjs so they can be
 * unit-tested (see windowSettings.test.ts).
 *
 * `spellcheck: false` is a privacy setting, not a preference: on Windows,
 * Chromium's spellchecker downloads its dictionaries from a Google server the
 * first time a text box is used. turnOffSpellchecker() switches it off on the
 * session as well.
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

/** An address on this computer that nothing answers on (the discard port). */
const NOWHERE = 'http://127.0.0.1:9/';

/**
 * Switch the spellchecker off for a session. Call before the window is made.
 * The two later settings only matter if something switches it back on: there is
 * then no language to fetch and no outside address to fetch it from. Neither
 * does anything on macOS, which uses its own spellchecker and downloads nothing.
 */
function turnOffSpellchecker(session) {
  session.setSpellCheckerEnabled(false);
  try {
    session.setSpellCheckerDictionaryDownloadURL(NOWHERE);
    session.setSpellCheckerLanguages([]);
  } catch (err) {
    console.warn('Spellchecker is off, but its settings could not be cleared:', err.message);
  }
}

module.exports = { windowPreferences, turnOffSpellchecker };
