/**
 * Electron Main Process
 * Spawns the Python FastAPI backend and creates the app window.
 */

const { app, BrowserWindow, dialog, ipcMain, Menu, nativeTheme, session, shell } = require('electron');
const { spawn } = require('child_process');
const path = require('path');
const http = require('http');
const { autoUpdater } = require('electron-updater');
const crypto = require('crypto');
const { pathToFileURL } = require('url');
const fs = require('fs');
const { isAllowedNavigation } = require('./navigation.cjs');
const { isPermissionAllowed } = require('./permissions.cjs');
const { newNonce, healthHeaders, isOwnBackend } = require('./backendIdentity.cjs');
const { buildMenuTemplate } = require('./menu.cjs');
const { createRunGuard, forgetRunWithPage, quitDialogOptions, choseToQuit } = require('./runGuard.cjs');
const { windowPreferences, turnOffSpellchecker } = require('./windowSettings.cjs');
const { backendTempEnv, claimRoot, createRoot, removeRoot, sweepStale, UNOWNED_MIN_AGE_MS } = require('./tempRoot.cjs');
const { appendBounded } = require('./errorLog.cjs');
const { createShutdown } = require('./shutdown.cjs');
const os = require('os');
const { nextStartupStep, STARTUP_TIMEOUT_MESSAGE } = require('./startupWait.cjs');
const {
  startupFailureDialog,
  earlyExitMessage,
  RESCUE_CHECK_TIMEOUT_MS,
} = require('./startupRescue.cjs');
const {
  downloadUrlFor,
  pickMacAsset,
  selfUpdateBlockedReason,
  BUNDLE_ID,
  FAILURE_MARKER_NAME,
  SWAP_LOG_NAME,
  isNewerVersion,
  decideRestart,
  shouldInstallOnQuit,
  NO_RELAUNCH,
  buildSwapScript,
} = require('./macUpdate.cjs');
const {
  prepareMacUpdate,
  readStagedUpdate,
  cleanStagingDir,
  bundleReaders,
  clearStaleSwapLock,
  recoverMissingApp,
  writeSwapScript,
  UPDATE_REJECTED,
} = require('./macUpdateInstaller.cjs');

const { createSwapLauncher } = require('./macSwap.cjs');
const {
  STATE_NAME, readState, writeState, isBlocked, settleAttempt, decideOffer,
} = require('./updateState.cjs');

// Per-session shared secret between the renderer and the Python backend.
// Passed to the backend via env and handed to the renderer over IPC (NOT via
// additionalArguments, which would expose it in `ps` output on a shared machine).
const API_TOKEN = crypto.randomBytes(32).toString('hex');

const BACKEND_PORT = 8765;
const DEV_SERVER = `http://localhost:5173`;
const isDev = !app.isPackaged;

// How often to re-check for updates while the app stays open (24 hours).
const DAILY_UPDATE_CHECK_MS = 24 * 60 * 60 * 1000;

let backendProcess = null;
// Folder the backend writes unredacted Word conversions into. Electron owns it
// (tempRoot.cjs) because the backend's own atexit cleanup does not run when it
// is killed. One per start; the backend is never restarted with the same one.
let conversionRoot = null;
let mainWindow = null;
let updateCheckInterval = null;
// Knows whether a run is in progress, so closing the app can ask first.
const runGuard = createRunGuard();
let quitQuestion = null;
// Guards against a second 568 MB download while the first is still running.
let macUpdateInFlight = false;
// What the macOS updater remembers between launches; see updateState.cjs.
let updateState = {};
// Promise of what reviewLastMacInstall() found; started before the engine is.
let macReview = null;
const QUIT_INSTALL_TIMEOUT_MS = 10000;
// How long the signature check may take (about a second is normal). At quit it
// must fit inside the limit above; after the button the user is waiting for it.
const QUIT_SIGNATURE_TIMEOUT_MS = 6000;
const BUTTON_SIGNATURE_TIMEOUT_MS = 30000;
// Set once the health check has passed and the app page is being loaded. Before
// that, a backend exit is a STARTUP failure and is reported by waitForBackend
// with a more useful message than the generic "engine stopped" dialog.
let backendReady = false;
// Why our own backend died during startup, if it did.
let backendFailure = null;
// The end of what the backend printed to stderr, so an early exit can be told
// apart: port held by another copy, or an engine that is missing a package.
let backendStderrTail = '';

/**
 * Wait for OUR backend to answer on its port, for as long as its process is
 * alive (see startupWait.cjs). Resolves true when it is ready, or false when
 * the user closed the app first.
 */
function waitForBackend(port) {
  return new Promise((resolve, reject) => {
    const startedAt = Date.now();

    const check = () => {
      // Our backend dying is terminal, and a healthy port does NOT prove
      // otherwise: an orphaned backend from a force-quit, or a second copy of
      // the app, answers on the same port without knowing THIS run's token.
      // Trusting it would open a window whose every request 401s.
      const step = nextStartupStep({
        failure: backendFailure,
        quitting: !!app.isQuitting,
        elapsedMs: Date.now() - startedAt,
      });
      if (step === 'stop') {
        resolve(false);
        return;
      }
      if (step === 'fail') {
        reject(new Error(backendFailure));
        return;
      }
      if (step === 'timeout') {
        reject(new Error(STARTUP_TIMEOUT_MESSAGE));
        return;
      }
      // `settled` stops one request from scheduling two follow-up polls when
      // destroy() also emits 'error' — otherwise the poll loop forks on itself.
      let settled = false;
      const retry = () => {
        if (settled) return;
        settled = true;
        setTimeout(check, 500);
      };

      // A fresh nonce per probe, never the token: the listener has not proved
      // who it is yet. Only our own backend can answer HMAC(token, nonce).
      const nonce = newNonce();
      const req = http.get(
        {
          host: '127.0.0.1',
          port,
          path: '/api/health',
          headers: healthHeaders(nonce),
        },
        (res) => {
          if (res.statusCode !== 200) {
            res.resume();
            retry();
            return;
          }
          let body = '';
          res.setEncoding('utf8');
          res.on('data', (chunk) => { body += chunk; });
          res.on('end', () => {
            let ours = false;
            try {
              // No proof (an older backend, or a stranger) = not ours, rather
              // than assume, since assuming is the bug this exists to fix.
              ours = isOwnBackend(JSON.parse(body), API_TOKEN, nonce);
            } catch {
              ours = false;
            }
            if (settled) return;
            if (ours) {
              settled = true;
              resolve(!app.isQuitting);
            } else {
              // Someone else is on our port. Keep polling: our own backend is
              // about to exit on "address already in use", and that sets
              // backendFailure, which the next tick reports properly.
              retry();
            }
          });
          res.on('error', retry);
        },
      );
      req.on('error', retry);
      req.setTimeout(1000, () => { req.destroy(); retry(); });
      req.end();
    };

    check();
  });
}

/**
 * True when the app may close. While a run is in progress the user is asked;
 * asking twice (a second Cmd+Q) waits on the one dialog already open.
 */
function mayQuit() {
  if (!runGuard.shouldAsk()) return Promise.resolve(true);
  if (!quitQuestion) {
    const options = quitDialogOptions();
    quitQuestion = (mainWindow
      ? dialog.showMessageBox(mainWindow, options)
      : dialog.showMessageBox(options)
    )
      .then(({ response }) => choseToQuit(response))
      .finally(() => { quitQuestion = null; });
  }
  return quitQuestion;
}

/** Ask, then quit if the user agrees. For the window's close button and Cmd+Q. */
function askThenQuit() {
  if (quitQuestion) return; // already on screen, and it will quit if agreed
  mayQuit().then((ok) => {
    if (!ok) return;
    runGuard.confirmQuit();
    app.quit();
  });
}

/** Show a native error dialog and quit. */
function showErrorWindow(title, message) {
  dialog.showErrorBox(title, message);
  app.quit();
}

/**
 * The engine did not start. setupAutoUpdater() never runs in that case, so a
 * release with a broken engine would strand its users on it: check for a newer
 * release here before quitting, and offer its download page if there is one.
 */
async function reportStartupFailure(message) {
  let checkResult = null;
  if (!isDev) {
    // Detect only. On Windows autoDownload defaults to true and would start a
    // half-gigabyte download into an app that is about to quit.
    autoUpdater.autoDownload = false;
    autoUpdater.autoInstallOnAppQuit = false;
    checkResult = await Promise.race([
      autoUpdater.checkForUpdates().catch(() => null),
      new Promise((resolve) => setTimeout(() => resolve(null), RESCUE_CHECK_TIMEOUT_MS)),
    ]);
  }

  const outcome = startupFailureDialog({
    failureMessage: message,
    currentVersion: app.getVersion(),
    checkResult,
  });
  if (outcome.kind === 'update') {
    const { response } = await dialog.showMessageBox(outcome.options);
    if (response === 0) await shell.openExternal(outcome.url);
    app.quit();
    return;
  }
  showErrorWindow(outcome.title, outcome.message);
}

/** Start the Python FastAPI backend. */
function startBackend() {
  const resourcesPath = isDev
    ? path.resolve(__dirname, '..', '..')   // repo root in dev
    : process.resourcesPath;

  const appRoot = isDev
    ? resourcesPath
    : path.join(resourcesPath, 'app');

  const isWin = process.platform === 'win32';

  // Find the Python executable (platform-aware)
  let pythonPath;
  if (isDev) {
    pythonPath = isWin
      ? path.join(appRoot, 'venv', 'Scripts', 'python.exe')
      : path.join(appRoot, 'venv', 'bin', 'python3.13');
  } else {
    pythonPath = isWin
      ? path.join(resourcesPath, 'bundled-python', 'python.exe')
      : path.join(resourcesPath, 'bundled-python', 'bin', 'python3');
  }

  sweepStale(os.tmpdir(), '', { unownedMinAgeMs: UNOWNED_MIN_AGE_MS });
  conversionRoot = createRoot(os.tmpdir());
  claimRoot(conversionRoot, process.pid);
  const rootForThisBackend = conversionRoot;

  console.log(`Starting backend: ${pythonPath} -m uvicorn backend.main:app --port ${BACKEND_PORT}`);

  backendProcess = spawn(pythonPath, [
    '-m', 'uvicorn', 'backend.main:app',
    '--port', String(BACKEND_PORT),
    '--host', '127.0.0.1',
    // On quit we send SIGTERM. Without a bound, uvicorn waits for any
    // in-flight request to finish — a redaction of a scanned folder can run
    // for minutes — and meanwhile holds port 8765, so the NEXT launch found
    // "another copy" and told the user to restart the computer. With the
    // bound it gives up on the request, runs its exit handlers (which delete
    // the converted-copy temp folder) and exits.
    '--timeout-graceful-shutdown', '3',
  ], {
    cwd: appRoot,
    env: {
      ...process.env,
      PYTHONPATH: path.join(appRoot, 'src', 'core'),
      RESOURCES_PATH: resourcesPath,
      TESSDATA_PREFIX: path.join(resourcesPath, 'bundled-tesseract', 'tessdata'),
      REDACTION_API_TOKEN: API_TOKEN,
      REDACTION_TEMP_ROOT: rootForThisBackend,
      // The engine ends itself if this process is killed (backend/parent_watch.py).
      REDACTION_PARENT_PID: String(process.pid),
      ...backendTempEnv(rootForThisBackend),
    },
    stdio: ['pipe', 'pipe', 'pipe'],
    // Windows only: python.exe is a console-subsystem binary, and a GUI
    // process spawning one gets a console ALLOCATED for it — a black command
    // window sitting alongside the app for as long as it is open. Node's
    // default for this option is false, so it has to be asked for. No effect
    // on macOS.
    windowsHide: true,
  });

  backendProcess.stdout.on('data', (data) => {
    console.log(`[backend] ${data.toString().trim()}`);
  });

  backendProcess.stderr.on('data', (data) => {
    console.error(`[backend] ${data.toString().trim()}`);
    if (!backendReady) backendStderrTail = (backendStderrTail + data.toString()).slice(-8192);
  });

  backendProcess.on('exit', (code, signal) => {
    console.log(`Backend exited with code ${code}, signal ${signal}`);
    removeRoot(rootForThisBackend);
    if (app.isQuitting) return;
    backendProcess = null;

    if (!backendReady) {
      // Died before we ever served a request. Overwhelmingly this is the port
      // already being held by an orphan or a second copy — uvicorn exits 1 on
      // "address already in use". A broken engine (missing package) also lands
      // here; earlyExitMessage tells the two apart from stderr. Hand it to
      // waitForBackend rather than racing it with a second, vaguer dialog.
      backendFailure = earlyExitMessage(backendStderrTail);
      return;
    }

    // Crashed mid-session. The UI cannot recover without a restart.
    runGuard.reset();
    dialog.showErrorBox(
      'Redaction Engine Stopped',
      'The redaction engine stopped unexpectedly. The app will now close — please reopen it to continue.',
    );
    app.quit();
  });

  backendProcess.on('error', (err) => {
    // The process could not be spawned at all (bad path, permissions, etc.).
    console.error('Failed to spawn backend:', err);
    removeRoot(rootForThisBackend);
    if (app.isQuitting) return;
    backendProcess = null;

    if (!backendReady) {
      backendFailure =
        `The redaction engine could not be started.\n\n${err.message}\n\nPlease reinstall the application.`;
      return;
    }

    dialog.showErrorBox(
      'Failed to Start',
      `The redaction engine could not be started.\n\n${err.message}\n\nPlease reinstall the application.`,
    );
    app.quit();
  });
}

const INDEX_PATH = path.join(__dirname, '..', 'dist', 'index.html');

/**
 * Create the main window, showing the "Starting up" page. It opens before the
 * engine is ready, so a slow start never looks like an app that did not open.
 */
function createWindow() {
  // The app is light-only. Without this, Windows 11 in dark mode paints a dark
  // title bar over it.
  nativeTheme.themeSource = 'light';
  // See windowSettings.cjs: the Windows spellchecker downloads dictionaries.
  turnOffSpellchecker(session.defaultSession);
  mainWindow = new BrowserWindow({
    width: 1100,
    height: 750,
    minWidth: 900,
    minHeight: 600,
    ...(process.platform === 'darwin'
      ? { titleBarStyle: 'hiddenInset' }
      : { autoHideMenuBar: true }),
    backgroundColor: '#F7F5F0',
    webPreferences: windowPreferences(path.join(__dirname, 'preload.cjs')),
  });

  // The app asks for no camera, microphone, location or notification access.
  // The one allowance is the clipboard write behind every Copy button; see
  // permissions.cjs.
  session.defaultSession.setPermissionRequestHandler((_wc, permission, callback) =>
    callback(isPermissionAllowed(permission)));

  const appUrl = isDev ? DEV_SERVER : pathToFileURL(INDEX_PATH).href;

  // Defence in depth. This window renders only its own content, so it has no
  // legitimate reason to open a second window or navigate anywhere else.
  // Denying both closes the entire class of popup/navigation escapes — the
  // class GHSA-9f4c-93c8-jc8g sits in — independently of the Electron version
  // underneath, which is what makes this worth having on its own.
  //
  // Deliberate external links are unaffected: they go through
  // shell.openExternal via the 'open-external' IPC handler. The page itself
  // never opens a window and never navigates.
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    console.warn(`Blocked attempt to open a window: ${url}`);
    return { action: 'deny' };
  });

  mainWindow.webContents.on('will-navigate', (event, url) => {
    // Reloads (and dev-server reloads) resolve to the app's own URL.
    if (isAllowedNavigation(url, appUrl)) return;
    console.warn(`Blocked navigation to: ${url}`);
    event.preventDefault();
  });

  // Replaced by loadApp() before it finishes on a fast start, which rejects.
  mainWindow.loadFile(path.join(__dirname, 'starting.html')).catch(() => {});

  mainWindow.on('close', (event) => {
    if (app.isQuitting || !runGuard.shouldAsk()) return;
    event.preventDefault();
    askThenQuit();
  });

  forgetRunWithPage(mainWindow.webContents, runGuard);

  mainWindow.on('closed', () => {
    mainWindow = null;
  });
}

/** Swap the "Starting up" page for the app itself, once the engine is ready. */
function loadApp() {
  if (isDev) {
    mainWindow.loadURL(DEV_SERVER);
  } else {
    mainWindow.loadFile(INDEX_PATH);
  }
}

// ── Auto-updater ──────────────────────────────────────────────────────

/** Path of the installed .app bundle, e.g. /Applications/Redaction Tool.app. */
function installedAppPath() {
  // exe is <bundle>.app/Contents/MacOS/<name> — three levels below the bundle.
  return path.resolve(path.dirname(app.getPath('exe')), '..', '..');
}

function isWritable(target) {
  try {
    fs.accessSync(target, fs.constants.W_OK);
    return true;
  } catch {
    return false;
  }
}

/**
 * Why macOS can't install this update itself, or null if it can.
 * Any reason at all sends the user down the manual-download path.
 */
function macSelfUpdateBlockedReason() {
  if (process.platform !== 'darwin') return 'not macOS';
  const appPath = installedAppPath();
  return selfUpdateBlockedReason({
    platform: process.platform,
    isPackaged: app.isPackaged,
    appPath,
    appWritable: isWritable(appPath),
    parentWritable: isWritable(path.dirname(appPath)),
  });
}

/** Add a line to the local error log. Fixed wording only: never a path or a name. */
function recordError(entry) {
  try {
    const line = JSON.stringify({ ...entry, recordedAt: new Date().toISOString() }) + '\n';
    appendBounded(path.join(app.getPath('userData'), 'error.log'), line);
  } catch (err) {
    console.error('Failed to write error log:', err);
  }
}

function logUpdateProblem(message) {
  console.error(message);
  recordError({ source: 'update', message });
}

/** Send to the renderer, tolerating a window that has since been closed. */
function sendToWindow(channel, ...args) {
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send(channel, ...args);
  }
}

const updateStatePath = () => path.join(app.getPath('userData'), STATE_NAME);

function saveUpdateState(state) {
  updateState = state;
  try {
    writeState(updateStatePath(), state);
  } catch (err) {
    logUpdateProblem(`Could not save the update state (${err.code})`);
  }
}

/** Do not install or download this version again unless the user asks. */
function blockUpdate(version) {
  saveUpdateState({ ...updateState, failedVersion: version });
}

/** Read and clear the marker the swap script writes when it fails, or null. */
function takeSwapFailure() {
  const markerPath = path.join(app.getPath('userData'), FAILURE_MARKER_NAME);
  try {
    const reason = fs.readFileSync(markerPath, 'utf8').trim();
    fs.unlinkSync(markerPath);
    return reason || null;
  } catch {
    return null; // No marker: the last swap either succeeded or never ran.
  }
}

/**
 * Find out at launch how the last macOS install went, wherever this copy was
 * opened from. Everything the swap script does happens after the app has exited
 * with stdio discarded, so without this a failed swap is invisible and the same
 * update is downloaded and fails again, forever.
 * @returns {Promise<{clear: boolean, failure: string | null}>} clear: false when
 *   a staging folder still holds the only copy of the app
 */
async function reviewLastMacInstall() {
  const saved = readState(updateStatePath());
  updateState = saved;
  // First, and before anything clears a staging folder.
  if (saved.attempt) {
    const outcome = await recoverMissingApp(saved.attempt.appPath, BUNDLE_ID);
    if (outcome !== 'nothing') {
      logUpdateProblem(`The app was missing after an interrupted install: ${outcome}`);
    }
    // Keep the attempt on record, and touch nothing, until it can be put back.
    if (outcome === 'failed') return { clear: false, failure: null };
  }
  const { state, failure } = settleAttempt(saved, {
    currentVersion: app.getVersion(), failure: takeSwapFailure(),
  });
  if (JSON.stringify(state) !== JSON.stringify(saved)) saveUpdateState(state);
  if (failure) logUpdateProblem(`Previous update did not install: ${failure}`);
  return { clear: true, failure };
}

/** Re-adopt an update staged before an earlier quit, or clear it if unusable. */
async function adoptStagedUpdate() {
  const appPath = installedAppPath();
  const staged = await readStagedUpdate(appPath, { bundleId: BUNDLE_ID });
  // Only a strictly NEWER version is adopted: a leftover older update must
  // never be swapped in over a newer copy the user installed by hand.
  if (staged && isNewerVersion(staged.version, app.getVersion())) {
    macSwap.setPending({ ...staged, appPath });
    console.log(`Re-using update ${staged.version} staged earlier`);
  } else {
    await cleanStagingDir(appPath);
  }
}

/**
 * Download and stage a macOS update, then tell the renderer it's ready.
 * Falls back to the manual-download prompt on any failure — this path must
 * never leave the user worse off than the notify-only behaviour it replaced.
 */
async function runMacSelfUpdate(info) {
  const asset = pickMacAsset(info.files);
  if (!asset) throw new Error('No downloadable file was published for this release');

  const downloadUrl = downloadUrlFor({ version: info.version, fileName: asset.url });
  if (!downloadUrl) throw new Error('Could not work out where to download the update from');

  const staged = await prepareMacUpdate({
    appPath: installedAppPath(),
    version: info.version,
    currentVersion: app.getVersion(),
    asset,
    downloadUrl,
    tempDir: app.getPath('temp'),
    expectedBundleId: BUNDLE_ID,
    onProgress: (percent) => sendToWindow('download-progress', percent),
  });

  macSwap.setPending({ ...staged, appPath: installedAppPath() });
  sendToWindow('update-downloaded', staged.version);
}

/**
 * Installs the staged macOS update, for "Restart & install" (which reopens the
 * app) and for an ordinary quit (which does not).
 *
 * The swap cannot happen from inside the running bundle, so it is handed to a
 * detached script that waits for this process to exit, replaces the app and, if
 * asked, relaunches it. macSwap.cjs makes sure that happens at most once.
 */
const macSwap = createSwapLauncher({
  // Paths come from where the app is installed, never from staged.json.
  decide: ({ appPath }, { relaunch }) => decideRestart({
    appPath, bundleId: BUNDLE_ID, currentVersion: app.getVersion(), exists: fs.existsSync,
    ...bundleReaders(relaunch ? BUTTON_SIGNATURE_TIMEOUT_MS : QUIT_SIGNATURE_TIMEOUT_MS),
    lstat: fs.lstatSync, uid: typeof process.getuid === 'function' ? process.getuid() : null,
  }),
  prepare: async ({ stagingDir, scriptPath }, { version, appPath }) => {
    if (!(await clearStaleSwapLock(stagingDir))) {
      throw Object.assign(new Error('An install is already under way'), { code: 'BUSY' });
    }
    // Rewrite the script from our own text so an edited swap.sh is never run.
    await writeSwapScript(scriptPath, buildSwapScript());
    saveUpdateState({ ...updateState, attempt: { version, appPath } });
  },
  start: ({ scriptPath, stagedApp, backupPath, stagingDir }, { appPath }, { relaunch }) => {
    const userData = app.getPath('userData');
    const child = spawn(
      '/bin/bash',
      [
        scriptPath, String(process.pid), appPath, stagedApp, backupPath, stagingDir,
        path.join(userData, SWAP_LOG_NAME), path.join(userData, FAILURE_MARKER_NAME),
        ...(relaunch ? [] : [NO_RELAUNCH]),
      ],
      { detached: true, stdio: 'ignore' }
    );
    child.unref();
    // Only a script that is really running may be left to it: otherwise the app
    // would close and nothing would ever reopen it.
    return new Promise((resolve, reject) => {
      child.once('spawn', resolve);
      child.once('error', reject);
    });
  },
  refuse: async ({ version, appPath }, reason) => {
    logUpdateProblem(`Downloaded update not installed: ${reason}`);
    blockUpdate(version);
    if (!(await cleanStagingDir(appPath))) logUpdateProblem('The refused update could not be deleted');
  },
  log: (reason) => logUpdateProblem(`Downloaded update kept for later: ${reason}`),
});

/**
 * Install a staged macOS update as the app closes, as Windows already does.
 * Without this only the "Restart & install" button installs it, so a release
 * whose screen is broken would strand Mac users on that release.
 */
function installStagedUpdateOnQuit() {
  return macSwap.installOnQuit({
    timeoutMs: QUIT_INSTALL_TIMEOUT_MS,
    allowed: (pending) => shouldInstallOnQuit({
      platform: process.platform,
      pending,
      currentVersion: app.getVersion(),
      previousSwapFailed: isBlocked(updateState, pending.version),
    }),
  });
}

function setupAutoUpdater() {
  // Windows (NSIS) auto-updates through electron-updater without a signature.
  //
  // macOS cannot: Squirrel.Mac rejects any update whose code signature doesn't
  // match the running app, and our ad-hoc signature changes every build. So we
  // let electron-updater DETECT the update and install it ourselves — see
  // macUpdate.cjs. autoDownload stays off on both branches of the Mac path.
  const canAutoUpdate = process.platform === 'win32';
  let macBlockedReason = macSelfUpdateBlockedReason();
  autoUpdater.autoDownload = canAutoUpdate;
  autoUpdater.autoInstallOnAppQuit = canAutoUpdate;

  if (process.platform === 'darwin') {
    if (macBlockedReason) console.log(`macOS self-update unavailable: ${macBlockedReason}`);
    macReview
      .then(({ clear, failure }) => {
        // The page has only just been asked to load.
        if (failure) setTimeout(() => sendToWindow('update-error', failure), 3000);
        if (!clear) macBlockedReason = 'the installed app is waiting to be restored';
        // Adopt an update staged before a previous quit rather than deleting it.
        // Deleting unconditionally meant anyone who postponed the restart
        // re-downloaded ~568 MB on every single launch, forever.
        if (!macBlockedReason) return adoptStagedUpdate();
      })
      .catch((err) => logUpdateProblem(`Could not review the last update (${err.code || err.name})`));
  }

  autoUpdater.on('update-available', (info) => {
    console.log(`Update available: ${info.version}`);
    if (!mainWindow) return;

    if (canAutoUpdate) {
      sendToWindow('update-available', info.version);
      return;
    }

    if (process.platform === 'darwin' && !macBlockedReason) {
      const step = decideOffer({
        offered: info.version, staged: macSwap.version(), installing: macSwap.installing(),
        downloading: macUpdateInFlight, state: updateState,
      });
      if (step === 'ready') {
        // Re-answering "ready" keeps the daily re-check from knocking the banner
        // back to "downloading" and re-fetching half a gigabyte.
        sendToWindow('update-downloaded', macSwap.version());
        return;
      }
      if (step === 'manual') {
        console.log(`Update ${info.version} failed to install before, so it is not downloaded again`);
        sendToWindow('update-available-manual', info.version);
        return;
      }
      if (step === 'downloading') {
        // Must not return silently: a manual "Check for Updates" leaves the UI
        // in `checking` and it reports a bogus "are you connected?" error.
        sendToWindow('update-available', info.version);
        return;
      }

      // Show the same downloading UI Windows gets, then do the work ourselves.
      macUpdateInFlight = true;
      macSwap.setPending(null); // the download clears the staging folder
      sendToWindow('update-available', info.version);
      runMacSelfUpdate(info)
        .catch((err) => {
          console.error('macOS self-update failed:', err.message);
          // It arrived intact and still cannot be used, so fetching it again
          // at every launch would not help.
          if (err.code === UPDATE_REJECTED) {
            logUpdateProblem(err.message);
            blockUpdate(info.version);
          }
          sendToWindow('update-available-manual', info.version);
        })
        .finally(() => {
          macUpdateInFlight = false;
        });
      return;
    }

    // Notify only — the renderer prompts a manual download.
    sendToWindow('update-available-manual', info.version);
  });

  autoUpdater.on('update-downloaded', (info) => {
    console.log('Update downloaded — will install on quit');
    sendToWindow('update-downloaded', info && info.version);
  });

  autoUpdater.on('error', (err) => {
    console.error('Auto-updater error:', err.message);
    // Surface the failure to the UI so it never hangs on "Downloading…".
    if (mainWindow) {
      mainWindow.webContents.send('update-error', err.message);
    }
  });

  autoUpdater.on('update-not-available', () => {
    console.log('No update available');
    if (mainWindow) {
      mainWindow.webContents.send('update-not-available');
    }
  });

  autoUpdater.on('download-progress', (progress) => {
    if (mainWindow) {
      mainWindow.webContents.send('download-progress', Math.round(progress.percent));
    }
  });

  // NOTE: For updates to work, the GitHub repo must be public, or GH_TOKEN must be
  // set in the environment. See package.json "publish" config for repo details.
  // Check for updates after a short delay to avoid blocking startup...
  setTimeout(() => autoUpdater.checkForUpdates().catch(() => {}), 10000);

  // ...then re-check once a day so a teacher who leaves the app open for days
  // still picks up new releases without restarting.
  updateCheckInterval = setInterval(
    () => autoUpdater.checkForUpdates().catch(() => {}),
    DAILY_UPDATE_CHECK_MS
  );
}

// ── IPC handlers ─────────────────────────────────────────────────────

ipcMain.handle('select-folder', async () => {
  const result = await dialog.showOpenDialog(mainWindow, {
    properties: ['openDirectory'],
    title: 'Select Document Folder',
  });
  if (result.canceled || result.filePaths.length === 0) return null;
  return result.filePaths[0];
});

ipcMain.handle('select-file', async () => {
  const result = await dialog.showOpenDialog(mainWindow, {
    properties: ['openFile'],
    title: 'Select Document',
    filters: [
      { name: 'Documents', extensions: ['pdf', 'doc', 'docx'] },
      { name: 'PDF', extensions: ['pdf'] },
      { name: 'Word', extensions: ['doc', 'docx'] },
    ],
  });
  if (result.canceled || result.filePaths.length === 0) return null;
  return result.filePaths[0];
});

ipcMain.handle('save-file-as', async (_event, defaultPath, kind) => {
  // De-identify mode writes plain text. A PDF-only filter here would rewrite
  // the .txt name the renderer suggested back to .pdf, contradicting the label
  // the user just read on screen.
  const isText = kind === 'txt';
  const result = await dialog.showSaveDialog(mainWindow, {
    title: isText ? 'Save De-identified Text As' : 'Save Redacted Document As',
    defaultPath: defaultPath || undefined,
    filters: isText
      ? [{ name: 'Text', extensions: ['txt'] }]
      : [{ name: 'PDF', extensions: ['pdf'] }],
  });
  if (result.canceled || !result.filePath) return null;
  return result.filePath;
});

ipcMain.handle('open-external', async (_event, url) => {
  // Only web pages and mail links. Every caller is hard-coded to one of
  // these; a file: URL from a compromised renderer would open a local file.
  let parsed;
  try {
    parsed = new URL(String(url));
  } catch {
    return;
  }
  if (parsed.protocol !== 'https:' && parsed.protocol !== 'mailto:') return;
  await shell.openExternal(parsed.href);
});

ipcMain.handle('set-run-in-progress', (_event, value) => {
  if (!runGuard.setRunInProgress(value)) {
    console.warn('Ignored set-run-in-progress: expected true or false');
  }
});

ipcMain.handle('get-api-token', () => API_TOKEN);

ipcMain.handle('restart-and-install', async () => {
  // Ask before the installer is started: it waits for this app to exit, so it
  // must never be running while the user decides to stay.
  if (!(await mayQuit())) return;
  if (process.platform === 'darwin') {
    const { ok, busy, message } = await macSwap.launch({ relaunch: true });
    if (busy) return; // a second press; the first is dealing with it
    if (!ok) {
      sendToWindow('update-error', message);
      return;
    }
    runGuard.confirmQuit();
    app.isQuitting = true;
    app.quit();
    return;
  }

  runGuard.confirmQuit();
  // isSilent=true, isForceRunAfter=true: install the update silently (no NSIS
  // wizard for the assisted oneClick:false installer) and relaunch the app
  // afterwards — a smooth, hands-off update for non-technical users (Windows).
  autoUpdater.quitAndInstall(true, true);
});

ipcMain.handle('check-for-updates', async () => {
  // In dev, autoUpdater is not set up — ignore silently
  if (isDev) return;
  await autoUpdater.checkForUpdates().catch(() => {});
});

ipcMain.handle('get-app-version', () => {
  return app.getVersion();
});

ipcMain.handle('log-error', (_event, payload) => recordError(payload));

// ── App lifecycle ─────────────────────────────────────────────────────

// Only one copy of the app may run at a time. A second copy would spawn a
// second backend that cannot bind port 8765, and its renderer would hold an api
// token the already-running backend rejects — a window where nothing works.
// Double-clicking the icon twice is an easy thing for anyone to do.
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    // Someone tried to open a second copy: surface the one already running.
    if (!mainWindow) return;
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.focus();
  });

  app.on('ready', async () => {
    const menuTemplate = buildMenuTemplate({
      platform: process.platform,
      isPackaged: app.isPackaged,
      appName: app.name,
    });
    Menu.setApplicationMenu(Menu.buildFromTemplate(menuTemplate));
    createWindow();
    // Before the engine, so a copy whose engine is broken still puts back an
    // app that went missing.
    if (process.platform === 'darwin' && !isDev) {
      macReview = reviewLastMacInstall();
      macReview.catch(() => {}); // reported by setupAutoUpdater()
    }

    try {
      startBackend();
      const ready = await waitForBackend(BACKEND_PORT);
      if (!ready || !mainWindow) return; // closed while starting up
      console.log('Backend is ready');
      backendReady = true;
      loadApp();
      if (!isDev) {
        setupAutoUpdater();
      }
    } catch (e) {
      console.error('Failed to start backend:', e);
      await reportStartupFailure(e.message);
    }
  });
}

app.on('window-all-closed', () => {
  app.isQuitting = true;
  app.quit();
});

/**
 * Stop the backend and wait for it. `kill()` alone only ASKS uvicorn to stop;
 * on macOS it kept running an in-flight redaction (and the port) after the app
 * window had gone. Ask, wait briefly for the exit, and force it if need be: an
 * orphaned backend blocks the next launch.
 */
function stopBackend() {
  if (!backendProcess) return Promise.resolve();
  const proc = backendProcess;
  backendProcess = null;
  return new Promise((resolve) => {
    const timer = setTimeout(() => {
      try { proc.kill('SIGKILL'); } catch { /* already gone */ }
      // Do not delete the folder yet: the killed process may still hold open
      // files in it (Windows refuses with EBUSY). Wait, bounded, for its exit;
      // the removal after the wait below then runs. If the exit never arrives,
      // quit anyway: the next launch's sweep removes the folder.
      const giveUp = setTimeout(resolve, 2000);
      proc.once('exit', () => { clearTimeout(giveUp); resolve(); });
    }, 6000);
    proc.once('exit', () => { clearTimeout(timer); resolve(); });
    try {
      proc.kill();
    } catch {
      clearTimeout(timer);
      resolve();
    }
  }).then(() => {
    if (conversionRoot) removeRoot(conversionRoot);
  });
}

// The order of all this, and why, is in shutdown.cjs. Every wait is bounded.
app.on('before-quit', createShutdown({
  isQuitting: () => !!app.isQuitting,
  shouldAsk: () => runGuard.shouldAsk(),
  ask: askThenQuit,
  onQuitting: () => {
    app.isQuitting = true;
    clearInterval(updateCheckInterval);
    updateCheckInterval = null;
  },
  hasWork: () => !!backendProcess || macSwap.hasWork(),
  stopBackend,
  installUpdate: installStagedUpdateOnQuit,
  quit: () => app.quit(),
  forceExit: () => app.exit(0),
  log: (message) => console.error('Problem while closing:', message),
}));
