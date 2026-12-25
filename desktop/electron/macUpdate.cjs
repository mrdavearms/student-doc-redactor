/**
 * macUpdate — pure decision logic for the macOS self-updater.
 *
 * WHY THIS EXISTS
 * ---------------
 * electron-updater's macOS path (Squirrel.Mac) cannot install our builds: it
 * refuses any update whose code signature does not match the running app, and
 * an ad-hoc signature has a different fingerprint on every single build. Buying
 * an Apple Developer ID would fix that; until then macOS was notify-only and a
 * teacher had to re-download and re-drag the app by hand.
 *
 * So we do the install ourselves: download the release asset, unpack the new
 * .app beside the old one, and swap the bundles after the app quits. Detection
 * still comes from electron-updater — only the download+install half is ours.
 *
 * WHAT THE SHA-512 CHECK IS AND IS NOT
 * ------------------------------------
 * `latest-mac.yml` and the .dmg come from the SAME GitHub release over the SAME
 * channel, so verifying one against the other proves the download was not
 * CORRUPTED. It proves nothing about authenticity — anyone able to publish a
 * release can publish a matching hash. There is no signature and no out-of-band
 * trust anchor anywhere in this path. Do not describe it as a security control.
 *
 * The genuine safety property is the swap: it keeps a backup, and it never
 * deletes that backup until the replacement is confirmed in place.
 *
 * Everything here is pure so it can be unit-tested; all I/O lives in
 * macUpdateInstaller.cjs. See tests/macUpdate.test.ts.
 */

const path = require('path');

// These three MUST stay in step with `build.appId` and `build.publish` in
// package.json. Detection reads the packaged app-update.yml (generated from
// that config) while the download is built from these constants, so a repo
// rename would break updates SILENTLY — detection keeps working and every
// download 404s back to the manual prompt. macUpdate.test.ts asserts they match.
const REPO_OWNER = 'mrdavearms';
const REPO_NAME = 'student-doc-redactor';
const BUNDLE_ID = 'au.com.antigravity.redaction-tool';

/** Name of the hidden folder we stage the new app in, beside the current one. */
const STAGING_DIR_NAME = '.redaction-tool-update';
/** Fixed name of the staged bundle, so it never depends on the installed or dmg name. */
const STAGED_APP_NAME = 'staged.app';
/** Records what is staged, so a relaunch reuses it instead of re-downloading. */
const STAGED_MARKER_NAME = 'staged.json';
/** Written by the swap script when it fails; read and cleared at next launch. */
const FAILURE_MARKER_NAME = 'update-failure.txt';
/** Folder inside the staging folder, held while a swap script is working. */
const SWAP_LOCK_NAME = 'swap.lock';
const SWAP_LOG_NAME = 'update-swap.log';
/** Last argument of the swap script when the app must stay closed afterwards. */
const NO_RELAUNCH = 'no-relaunch';

/**
 * Turn a `files[].url` from latest-mac.yml into a URL path segment.
 *
 * VERIFIED against a real build: electron-builder writes the *published* name
 * into the manifest, and that name already has spaces replaced by dashes
 * (`Redaction-Tool-1.6.2-arm64.dmg`) even though the local artifact on disk is
 * `Redaction Tool-1.6.2-arm64.dmg`. electron-updater does the same substitution
 * (`GitHubProvider`: `p.replace(/ /g, "-")`) rather than percent-encoding, so we
 * match it — percent-encoding a space here would 404.
 *
 * Returns null for anything that is not a plain filename, so a manifest we do
 * not control cannot point the download at another path or host.
 */
function safeAssetName(name) {
  if (typeof name !== 'string' || name.length === 0) return null;
  if (name.includes('/') || name.includes('\\') || name.includes('..')) return null;
  return encodeURIComponent(name.replace(/ /g, '-'));
}

/**
 * Build the GitHub download URL for a release asset.
 * Release tags in this repo are always `v<version>` (see CLAUDE.md, CI/CD).
 */
function downloadUrlFor({ owner = REPO_OWNER, repo = REPO_NAME, version, fileName }) {
  if (!version) return null;
  const safe = safeAssetName(fileName);
  if (!safe) return null;
  const tag = version.startsWith('v') ? version : `v${version}`;
  return `https://github.com/${owner}/${repo}/releases/download/${tag}/${safe}`;
}

/**
 * Choose which published file to download from a latest-mac.yml `files` list.
 *
 * Two rules that both exist to avoid silent breakage on a FUTURE release:
 *
 * 1. `.dmg` is preferred over `.zip`. The zip branch has never run in
 *    production; if a zip target is added later it must not silently become
 *    every Mac user's install path on the release that adds it.
 * 2. When several candidates remain, the architecture must disambiguate them.
 *    electron-updater has `filterFilesForArch()` for exactly this reason. If we
 *    still cannot tell them apart we return null, which falls back to a manual
 *    download rather than handing an Intel build to an Apple Silicon Mac.
 */
function pickMacAsset(files, arch = process.arch) {
  if (!Array.isArray(files)) return null;
  const candidates = files.filter(
    (f) => f && typeof f.url === 'string' && /\.(dmg|zip)$/i.test(f.url)
  );
  if (candidates.length === 0) return null;

  const dmgs = candidates.filter((f) => f.url.toLowerCase().endsWith('.dmg'));
  const pool = dmgs.length > 0 ? dmgs : candidates;
  if (pool.length === 1) return pool[0];

  const tokens = arch === 'arm64' ? ['arm64', 'aarch64'] : ['x64', 'x86_64', 'intel'];
  const matches = pool.filter((f) => tokens.some((t) => f.url.toLowerCase().includes(t)));
  return matches.length === 1 ? matches[0] : null;
}

/**
 * Exchange two folders in one step, so that at every instant there is a whole
 * app at the installed path. macOS can do this (`renamex_np` with RENAME_SWAP,
 * value 2) but has no command for it. osascript is part of macOS on every
 * version we support and can make the call; python3, perl and the like are not
 * guaranteed. Kept free of single quotes: the script holds it in a pair of them.
 */
const EXCHANGE_JS =
  'function run(a){ObjC.bindFunction("renamex_np",["int",["char *","char *","unsigned int"]]);' +
  'if($.renamex_np(a[0],a[1],2)!==0)throw new Error("refused");}';

/**
 * The shell script that performs the swap after the app has quit.
 *
 * It runs detached, outliving the process that spawned it. Positional args:
 *   $1 pid of the quitting app   $2 installed .app   $3 staged .app
 *   $4 backup path   $5 staging dir   $6 log file   $7 failure-marker file
 *   $8 NO_RELAUNCH when the user simply quit, so the app must not reopen
 *
 * These things are load-bearing and most were a real defect first:
 *
 * - NOT `set -e`. An error must reach the rollback, not abort before it.
 * - One script at a time. `mkdir` either makes the lock or fails, so a second
 *   script leaves without touching anything. It never removes a lock it did not
 *   make: a stale one is cleared by the app before it starts a script
 *   (clearStaleSwapLock), where nothing can be running alongside.
 * - The exchange is one step. Whether it happened is judged by which folder is
 *   now at the installed path, not by what osascript reports.
 * - If the exchange is refused (another kind of disk, osascript blocked by a
 *   school's security software) it falls back to two moves. A power cut between
 *   those leaves the old app at $BACKUP; the script puts it back when it
 *   starts, and so does the app (recoverMissingApp) from wherever it is opened.
 * - The rollback's exit status IS checked before anything is deleted. An
 *   earlier version deleted the staging directory — which contains the backup —
 *   without checking, so a failed rollback left the user with no app at all.
 * - Another copy running from the same bundle (a second user on a shared Mac, or
 *   the app reopened at once) means not now: the update is kept for next time.
 *   `ps` and not `pgrep`: ps may read other users' program paths, and matching
 *   its output here needs no care over the space or full stop in the name.
 * - It writes a log and a failure marker. Everything here happens after the app
 *   has exited, with stdio discarded, so without these a failure is completely
 *   invisible. A copy that failed to install is kept while it is whole, so
 *   "Restart & install" can try again without another download.
 *
 * Absolute paths for the binaries: this runs detached with the user's own
 * environment, and the installer half is already careful to do the same.
 *
 * No `xattr -dr com.apple.quarantine`. A programmatic download never carries a
 * quarantine flag, so it did nothing useful — while being an explicit Gatekeeper
 * bypass, and /usr/bin/xattr is a python3 shim that can pop the Command Line
 * Tools installer on a machine that lacks them.
 */
function buildSwapScript() {
  return `#!/bin/bash
# Generated by Redaction Tool. Replaces the app bundle after the app exits.
PID="$1"; TARGET="$2"; STAGED="$3"; BACKUP="$4"; STAGING="$5"; LOG="$6"; MARKER="$7"; RELAUNCH="$8"
LOCK="$STAGING/${SWAP_LOCK_NAME}"

log()  { /bin/echo "[$(/bin/date +%Y-%m-%dT%H:%M:%S)] $*" >> "$LOG" 2>/dev/null; }
fail() { log "FAILED: $*"; /bin/echo "$*" > "$MARKER" 2>/dev/null; }

# A logout or shutdown sends SIGTERM just as the app exits. Finish first.
trap '' TERM HUP INT

if /bin/mkdir "$LOCK" 2>/dev/null; then
  trap '/bin/rm -rf -- "$LOCK"' EXIT
  /bin/echo "$$" > "$LOCK/pid"
elif [ -d "$LOCK" ]; then
  log "another installer is already at work, so this one did nothing"
  exit 0
else
  LOCK=""
fi

log "swap starting (pid $PID)"

# Wait up to 60s for the old app to let go of its files.
for _ in $(/usr/bin/seq 1 300); do
  kill -0 "$PID" 2>/dev/null || break
  /bin/sleep 0.2
done
if kill -0 "$PID" 2>/dev/null; then
  fail "The app did not close in time, so the update was not installed."
  exit 1
fi

# An earlier install was cut off between its two moves: put the app back.
if [ ! -e "$TARGET" ] && [ -d "$BACKUP" ]; then
  /bin/mv -- "$BACKUP" "$TARGET" && log "restored the app after an interrupted install"
fi

if [ -z "$LOCK" ] || [ ! -d "$TARGET" ] || [ ! -d "$STAGED" ]; then
  fail "The downloaded update is no longer available."
  [ -d "$TARGET" ] && [ ! -d "$STAGED" ] && /bin/rm -rf -- "$STAGING"
  [ "$RELAUNCH" = "${NO_RELAUNCH}" ] && exit 1
  /usr/bin/open "$TARGET"
  exit 1
fi

# Is anything running from inside the installed app? The app's own helpers take
# a moment to go. If ps shows nothing at all it did not work: assume yes.
REAL="$(cd -P -- "$TARGET" 2>/dev/null && pwd -P)"
in_use() {
  local running
  running="$(/bin/ps -axww -o comm= 2>/dev/null)"
  [ -z "$running" ] && return 0
  case "$running" in
    *"$TARGET/Contents/"* | *"\${REAL:-$TARGET}/Contents/"*) return 0 ;;
  esac
  return 1
}
for _ in $(/usr/bin/seq 1 50); do
  in_use || break
  /bin/sleep 0.2
done
if in_use; then
  log "another copy of the app is open, so the update was left for next time"
  [ "$RELAUNCH" = "${NO_RELAUNCH}" ] && exit 0
  /usr/bin/open "$TARGET"
  exit 0
fi

# Swap the two folders in one step. True only if the new app is now in place.
folder_id() { /usr/bin/stat -f %i "$1" 2>/dev/null; }
exchange() {
  local new helper
  new="$(folder_id "$STAGED")"
  /usr/bin/osascript -l JavaScript -e '${EXCHANGE_JS}' "$STAGED" "$TARGET" >/dev/null 2>&1 &
  helper=$!
  for _ in $(/usr/bin/seq 1 100); do
    kill -0 "$helper" 2>/dev/null || break
    /bin/sleep 0.1
  done
  kill -9 "$helper" 2>/dev/null
  wait "$helper" 2>/dev/null
  [ -n "$new" ] && [ "$(folder_id "$TARGET")" = "$new" ]
}

/bin/rm -rf -- "$BACKUP"
if exchange; then
  log "swap succeeded"
  # The old app now has the staged copy's name. Rename it before deleting it, so
  # a half-deleted old app can never be taken for an update.
  /bin/mv -- "$STAGED" "$BACKUP" && /bin/rm -rf -- "$STAGING"
  [ "$RELAUNCH" = "${NO_RELAUNCH}" ] && exit 0
  # Give the old backend a moment to release port 8765, or the relaunched app
  # meets the "another copy is already running" dialog (see CLAUDE.md rule 55).
  /bin/sleep 2
  /usr/bin/open "$TARGET"
  exit 0
fi
log "could not swap in one step, so moving one after the other"

if ! /bin/mv -- "$TARGET" "$BACKUP"; then
  fail "The update could not replace the installed app."
  [ "$RELAUNCH" = "${NO_RELAUNCH}" ] && exit 1
  /usr/bin/open "$TARGET"
  exit 1
fi
if /bin/mv -- "$STAGED" "$TARGET"; then
  log "swap succeeded"
  /bin/rm -rf -- "$STAGING"
  [ "$RELAUNCH" = "${NO_RELAUNCH}" ] && exit 0
  /bin/sleep 2
  /usr/bin/open "$TARGET"
  exit 0
fi

# Swap failed. Restore the original, and only then clean up.
fail "The update could not be installed, so the previous version was restored."
if /bin/mv -- "$BACKUP" "$TARGET"; then
  log "rolled back to the previous version"
  [ -d "$STAGED" ] || /bin/rm -rf -- "$STAGING"
else
  log "ROLLBACK FAILED - the previous version is still at $BACKUP"
fi
[ "$RELAUNCH" = "${NO_RELAUNCH}" ] && exit 1
/bin/sleep 2
/usr/bin/open "$TARGET"
exit 1
`;
}

/**
 * Why this install can't update itself in place — or null when it can.
 *
 * Every non-null answer sends the user down the existing manual-download path,
 * so an install we don't understand degrades to the old behaviour rather than
 * attempting a swap that might strand them without an app.
 */
function selfUpdateBlockedReason({ platform, isPackaged, appPath, appWritable, parentWritable }) {
  if (platform !== 'darwin') return 'not macOS';
  if (!isPackaged) return 'development build';
  if (typeof appPath !== 'string' || !appPath.endsWith('.app')) {
    return 'not an application bundle';
  }
  // Running straight from the mounted disk image: there is nothing installed to
  // replace, and /Volumes is read-only. They need to drag it across first.
  if (appPath.startsWith('/Volumes/')) return 'running from the disk image';
  if (!parentWritable || !appWritable) return 'no permission to replace the app';
  return null;
}

/**
 * Is a previously staged update still usable for the version now on offer?
 *
 * Without this the staging folder was deleted at every launch and a pending
 * update was re-downloaded in full — ~568 MB per launch, indefinitely, for
 * anyone who kept postponing the restart.
 */
function stagedUpdateIsUsable(marker, { version, bundleId }) {
  if (!marker || typeof marker !== 'object') return false;
  if (!marker.version || !marker.stagedApp || !marker.scriptPath) return false;
  if (version && marker.version !== version) return false;
  if (bundleId && marker.bundleId && marker.bundleId !== bundleId) return false;
  return true;
}

/**
 * Is `candidate` strictly newer than `current`? Numeric dotted compare, so
 * 1.10.0 > 1.9.9; a pre-release tag sorts below its own release. Anything that
 * is not a dotted version is "not newer", so a damaged marker is never adopted.
 */
function isNewerVersion(candidate, current) {
  const parse = (v) => {
    const m = /^(\d+(?:\.\d+)*)(?:-([0-9A-Za-z.-]+))?(?:\+.*)?$/.exec(String(v == null ? '' : v).trim());
    return m ? { nums: m[1].split('.').map(Number), pre: m[2] || null } : null;
  };
  const a = parse(candidate);
  const b = parse(current);
  if (!a || !b) return false;
  for (let i = 0; i < Math.max(a.nums.length, b.nums.length); i++) {
    const x = a.nums[i] || 0;
    const y = b.nums[i] || 0;
    if (x !== y) return x > y;
  }
  if (a.pre === b.pre) return false;
  if (a.pre === null) return true; // release beats its own pre-release
  if (b.pre === null) return false;
  const pa = a.pre.split('.');
  const pb = b.pre.split('.');
  for (let i = 0; i < Math.max(pa.length, pb.length); i++) {
    if (pa[i] === undefined) return false;
    if (pb[i] === undefined) return true;
    if (pa[i] === pb[i]) continue;
    const na = /^\d+$/.test(pa[i]);
    const nb = /^\d+$/.test(pb[i]);
    if (na && nb) return Number(pa[i]) > Number(pb[i]);
    if (na !== nb) return nb; // numeric identifiers sort below text ones
    return pa[i] > pb[i];
  }
  return false;
}

/**
 * Should an ordinary quit install the staged macOS update?
 *
 * Only a strictly newer version, checked again here although adoption checked
 * it too. decideRestart() then re-verifies the bundle itself, exactly as for
 * "Restart & install". Not after a failed attempt in the same session: an
 * install that always fails must not repeat by itself on every quit.
 */
function shouldInstallOnQuit({
  platform, pending, currentVersion, previousSwapFailed,
}) {
  if (platform !== 'darwin' || !pending) return false;
  if (previousSwapFailed) return false;
  return isNewerVersion(pending.version, currentVersion);
}

/**
 * Every path the staged update uses, derived from where the app is installed.
 * The install step uses these and never the paths written in staged.json, which
 * is a file another process could have edited.
 */
function stagingPaths(appPath) {
  const stagingDir = path.join(path.dirname(appPath), STAGING_DIR_NAME);
  return {
    stagingDir,
    stagedApp: path.join(stagingDir, STAGED_APP_NAME),
    backupPath: path.join(stagingDir, 'previous.app'),
    scriptPath: path.join(stagingDir, 'swap.sh'),
  };
}

/**
 * Is the staging area safe to install from? `entries` are lstat results (or
 * null when missing) for the staging folder and the staged bundle. Each must
 * be a real directory (not a symlink), owned by `uid`, and not writable by
 * group or others, so no other local account could have swapped the contents.
 */
function stagingIsTrusted(entries, uid) {
  if (!Array.isArray(entries) || entries.length === 0) return false;
  return entries.every((st) =>
    !!st &&
    !st.isSymbolicLink() &&
    st.isDirectory() &&
    (uid === null || st.uid === uid) &&
    (st.mode & 0o022) === 0
  );
}

/** Can this lstat result be the program inside an app? */
function isRunnableFile(st) {
  return !!st && st.isFile() && st.size > 0 && (st.mode & 0o111) !== 0;
}

/**
 * Look at the bundle itself, not at what staged.json says about it, and decide
 * whether it may replace the running app. All reading is injected.
 *
 * The version matters most: staged.json once said 9.9.9 over a 1.0.0 bundle and
 * the older app was installed. The program file and the signature catch a copy
 * that something has partly deleted since it was unpacked. The signature is
 * ad-hoc, so it proves the copy is COMPLETE and unaltered, not who made it.
 *
 * @returns {Promise<{verdict: 'ok' | 'bad' | 'unknown', reason?: string}>}
 *   'unknown' means a check could not be finished, which is no reason to throw
 *   a half-gigabyte download away.
 */
async function judgeBundle({
  app, bundleId, currentVersion,
  readBundleId, readBundleVersion, statExecutable, verifySignature,
}) {
  const bad = (reason) => ({ verdict: 'bad', reason });
  try {
    if ((await readBundleId(app)) !== bundleId) return bad('a different application');
    if (!isNewerVersion(await readBundleVersion(app), currentVersion)) {
      return bad('not newer than the running version');
    }
    if (!isRunnableFile(await statExecutable(app))) {
      return bad('the program file is missing or damaged');
    }
    const signature = await verifySignature(app);
    if (signature === 'unknown') return { verdict: 'unknown', reason: 'the check did not finish in time' };
    if (signature !== 'valid') return bad('the contents do not match the signature');
    return { verdict: 'ok' };
  } catch {
    return bad('the application could not be read');
  }
}

/**
 * Decide whether the staged update may be installed, for "Restart & install"
 * and for an ordinary quit alike. Pure: file checks are injected.
 * Returns { action: 'install', paths }, or { action: 'abort', message, reason,
 * clean: true }, or { action: 'later', message, reason } when the copy may be
 * fine but could not be checked in time. Every abort asks for the staging
 * folder to be deleted so an unusable ~1 GB bundle is not re-adopted at the
 * next launch. `message` is for the user, `reason` for the log.
 */
async function decideRestart({ appPath, exists, lstat, uid, ...bundleChecks }) {
  const paths = stagingPaths(appPath);
  const unverified = 'The downloaded update could not be verified.';
  if (lstat) {
    let entries;
    try {
      entries = [lstat(paths.stagingDir), lstat(paths.stagedApp)];
    } catch {
      entries = null;
    }
    if (!stagingIsTrusted(entries, uid === undefined ? null : uid)) {
      return { action: 'abort', clean: true, message: unverified, reason: 'the update folder is not private' };
    }
  }
  if (!exists(paths.scriptPath) || !exists(paths.stagedApp)) {
    return {
      action: 'abort', clean: true,
      message: 'The downloaded update is no longer available.', reason: 'files are missing',
    };
  }
  const { verdict, reason } = await judgeBundle({ app: paths.stagedApp, ...bundleChecks });
  if (verdict === 'bad') return { action: 'abort', clean: true, message: unverified, reason };
  if (verdict === 'unknown') {
    return { action: 'later', message: 'The downloaded update could not be checked in time.', reason };
  }
  return { action: 'install', paths };
}

module.exports = {
  shouldInstallOnQuit,
  NO_RELAUNCH,
  stagingIsTrusted,
  decideRestart,
  isRunnableFile,
  judgeBundle,
  STAGED_APP_NAME,
  isNewerVersion,
  stagingPaths,
  REPO_OWNER,
  REPO_NAME,
  BUNDLE_ID,
  STAGING_DIR_NAME,
  STAGED_MARKER_NAME,
  FAILURE_MARKER_NAME,
  SWAP_LOG_NAME,
  SWAP_LOCK_NAME,
  safeAssetName,
  downloadUrlFor,
  pickMacAsset,
  selfUpdateBlockedReason,
  stagedUpdateIsUsable,
  buildSwapScript,
};
