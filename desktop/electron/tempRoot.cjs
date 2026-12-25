/**
 * The folder Word conversions are written to.
 *
 * Converted PDFs are full, UNREDACTED copies of a student's document. Python
 * used to create and delete this folder itself, but its `atexit` cleanup never
 * runs when the backend is killed: Node's kill() ends python.exe forcibly on
 * Windows, and the 6-second SIGKILL fallback skips it on macOS. Electron
 * outlives the backend, so Electron owns the folder: it creates it, hands the
 * path to the backend, deletes it after the backend exits on any path, and
 * sweeps leftovers from earlier crashes at launch.
 *
 * Kept separate from main.cjs so it can be unit-tested (see tempRoot.test.ts).
 */
const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');

const PREFIX = 'redaction-tool-';
// Python's own fallback folder (a manual uvicorn or pytest run). Not ours to sweep.
const PYTHON_PREFIX = 'redaction-tool-py-';
/** Names the app process that is using the folder. Beside the backend's files, never read by it. */
const OWNER_FILE = 'owner.pid';
/**
 * A folder that does not say who owns it may have been made a moment ago, or by
 * a version older than the owner file, so it is only swept once it is this old.
 */
const UNOWNED_MIN_AGE_MS = 60 * 60 * 1000;

/** Make a private (mkdtemp, mode 0700 on POSIX) directory under `tmpdir`. */
function createRoot(tmpdir) {
  return fs.mkdtempSync(path.join(tmpdir, PREFIX));
}

/** Record that process `pid` is using `root`. Never throws: an unclaimed folder is still swept by age. */
function claimRoot(root, pid) {
  try {
    fs.writeFileSync(path.join(root, OWNER_FILE), String(pid), { mode: 0o600 });
  } catch {
    // Without it another copy starting up falls back to the folder's age.
  }
}

/** The program a process is running, or null when this system cannot say. */
function commandOf(pid) {
  if (process.platform === 'win32') return null;
  try {
    return execFileSync('/bin/ps', ['-p', String(pid), '-o', 'comm='], {
      encoding: 'utf8', timeout: 2000, stdio: ['ignore', 'pipe', 'ignore'],
    }).trim() || null;
  } catch {
    return null;
  }
}

/**
 * Is `pid`, recorded at `claimedAt`, still the copy of the app that wrote it?
 * Process numbers are reused, and a folder of unredacted copies kept for the
 * wrong process would never be deleted. So a number from before the computer
 * last started, this process's own number (it has made no folder yet), another
 * user's process, and a different program all count as gone.
 */
function isLiveOwner(pid, claimedAt, {
  bootedAt = Date.now() - os.uptime() * 1000,
  commandOf: command = commandOf,
} = {}) {
  if (pid === process.pid || claimedAt < bootedAt) return false;
  try {
    process.kill(pid, 0);
  } catch {
    return false; // gone, or (EPERM) someone else's
  }
  const name = command(pid);
  return name === null || /redaction tool|electron/i.test(name);
}

/** The recorded owner of `root` and when it was recorded, or null if unreadable. */
function readOwner(root) {
  try {
    const file = path.join(root, OWNER_FILE);
    const st = fs.lstatSync(file);
    const text = st.isFile() ? fs.readFileSync(file, 'utf8').trim() : '';
    return /^[1-9]\d*$/.test(text) ? { pid: Number(text), claimedAt: st.mtimeMs } : null;
  } catch {
    return null;
  }
}

/**
 * Temp-folder variables for the backend, pointing at a private folder inside
 * `root`. pytesseract writes each page it reads to the system temp folder as an
 * image, and a killed backend leaves those behind. In here they go with the
 * root: on exit, or in the next launch's sweep. Python reads TMPDIR, TEMP and
 * TMP; Windows programs read the last two.
 */
function backendTempEnv(root) {
  const dir = path.join(root, 'tmp');
  fs.mkdirSync(dir, { mode: 0o700 });
  return { TMPDIR: dir, TEMP: dir, TMP: dir };
}

/** Delete `root` and everything in it. Returns false if it could not. */
function removeRoot(root) {
  try {
    fs.rmSync(root, { recursive: true, force: true });
    return true;
  } catch {
    return false;
  }
}

/**
 * Remove leftover `redaction-tool-*` directories directly under `tmpdir`,
 * except `keep`. Symlinks are never followed or removed, and on POSIX only
 * directories owned by the current user are touched. Never throws.
 *
 * A folder another running copy of the app is using is left alone: a
 * development copy and an installed copy do not share the single-instance lock.
 * @returns {string[]} the paths removed.
 */
function sweepStale(tmpdir, keep, { unownedMinAgeMs = 0, isAlive = isLiveOwner } = {}) {
  const removed = [];
  let names;
  try {
    names = fs.readdirSync(tmpdir);
  } catch {
    return removed;
  }
  for (const name of names) {
    if (!name.startsWith(PREFIX) || name.startsWith(PYTHON_PREFIX)) continue;
    const full = path.join(tmpdir, name);
    if (keep && full === keep) continue;
    try {
      const st = fs.lstatSync(full);
      if (!st.isDirectory()) continue; // lstat: a symlink is not a directory
      if (typeof process.getuid === 'function' && st.uid !== process.getuid()) continue;
      const owner = readOwner(full);
      const tooNew = unownedMinAgeMs > 0 && Date.now() - st.mtimeMs < unownedMinAgeMs;
      if (owner ? isAlive(owner.pid, owner.claimedAt) : tooNew) continue;
      if (removeRoot(full)) removed.push(full);
    } catch {
      // Vanished or unreadable: leave it.
    }
  }
  return removed;
}

module.exports = {
  UNOWNED_MIN_AGE_MS,
  backendTempEnv,
  claimRoot,
  createRoot,
  isLiveOwner,
  removeRoot,
  sweepStale,
};
