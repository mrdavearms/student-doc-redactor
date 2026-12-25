/**
 * macUpdateInstaller — the I/O half of the macOS self-updater.
 *
 * Downloads a release asset, checks it against the SHA-512 published in
 * latest-mac.yml, unpacks the new .app into a hidden folder BESIDE the
 * installed one, and writes the script that swaps them after the app quits.
 *
 * Nothing here touches the installed app. The destructive step happens only in
 * the swap script, only after our process has exited, and only with a backup in
 * place. See macUpdate.cjs for the reasoning and the pure helpers.
 */

const fs = require('fs');
const fsp = require('fs/promises');
const os = require('os');
const path = require('path');
const https = require('https');
const crypto = require('crypto');
const { execFile } = require('child_process');
const { promisify } = require('util');

const {
  STAGING_DIR_NAME,
  STAGED_MARKER_NAME,
  buildSwapScript,
  stagedUpdateIsUsable,
  stagingIsTrusted,
  stagingPaths,
  isRunnableFile,
  judgeBundle,
  SWAP_LOCK_NAME,
  STAGED_APP_NAME,
} = require('./macUpdate.cjs');

const execFileAsync = promisify(execFile);

/**
 * Electron's `fs` presents app.asar as a folder, so it cannot delete a tree
 * with a packaged app in it. 'original-fs' is the same module without that.
 * It exists only inside Electron; the checks run in plain Node.
 */
function unpatchedFs() {
  try {
    return require('original-fs');
  } catch {
    return fs;
  }
}
const deleteTree = (dir) => unpatchedFs().promises.rm(dir, { recursive: true, force: true });

// Redirect budget for the GitHub release download (github.com → release-assets.githubusercontent.com).
const MAX_REDIRECTS = 5;
// The staged copy is a full second copy of a ~1 GB app, plus the download itself.
const REQUIRED_FREE_BYTES = 3 * 1024 * 1024 * 1024;

// The download owns 0-90% of the reported progress; staging owns the rest.
// The renderer's stall watchdog is reset only by a CHANGE in percent, and the
// ~1 GB `ditto` reports nothing, so without these staging ticks a slow disk
// makes a perfectly successful update report itself as timed out.
const DOWNLOAD_PROGRESS_CEILING = 90;
// Nobody is waiting on this one, unlike the same check at quit (main.cjs).
const STAGING_SIGNATURE_TIMEOUT_MS = 80000;
/** `code` of the error for a release that downloaded properly but must not be installed. */
const UPDATE_REJECTED = 'UPDATE_REJECTED';
const STAGE_PROGRESS = { mounted: 92, copied: 96, verified: 98 };

/**
 * Stream a URL to disk, hashing as we go.
 *
 * Hashing during the download rather than re-reading afterwards matters here:
 * the asset is over half a gigabyte and re-reading it would double the wait on
 * a school laptop.
 */
function downloadWithHash(url, destPath, onProgress, redirectsLeft = MAX_REDIRECTS) {
  return new Promise((resolve, reject) => {
    // 'wx' fails if the path already exists, so a symlink planted at a
    // predictable temp path cannot redirect this write onto a user's document.
    const file = fs.createWriteStream(destPath, { flags: 'wx', mode: 0o600 });
    let settled = false;

    const done = (err, value) => {
      if (settled) return;
      settled = true;
      // pipe() does not tear down the counterpart, so an error on either side
      // would otherwise hold the socket and the file descriptor for the rest of
      // the session — and a deleted-but-open file keeps its disk blocks.
      file.destroy();
      if (err) reject(err);
      else resolve(value);
    };

    file.on('error', (err) => done(err));

    const get = (target, hops) => {
      const request = https.get(
        target,
        { headers: { 'User-Agent': 'RedactionTool-Updater', Accept: 'application/octet-stream' } },
        (res) => {
          const { statusCode, headers } = res;

          if (statusCode >= 300 && statusCode < 400 && headers.location) {
            res.resume();
            if (hops <= 0) {
              done(new Error('Too many redirects while downloading the update'));
              return;
            }
            get(new URL(headers.location, target).toString(), hops - 1);
            return;
          }

          if (statusCode !== 200) {
            res.resume();
            done(new Error(`Download failed with HTTP ${statusCode}`));
            return;
          }

          const total = Number(headers['content-length']) || 0;
          const hash = crypto.createHash('sha512');
          let received = 0;
          let lastReported = -1;

          res.on('data', (chunk) => {
            hash.update(chunk);
            received += chunk.length;
            if (total > 0 && onProgress) {
              const percent = Math.floor((received / total) * DOWNLOAD_PROGRESS_CEILING);
              // One event per whole percent — a 64 KB chunk each would be tens
              // of thousands of IPC messages.
              if (percent !== lastReported) {
                lastReported = percent;
                onProgress(percent);
              }
            }
          });

          res.on('error', (err) => done(err));

          let digest = null;
          file.on('finish', () => {
            digest = hash.digest('base64');
          });
          // Resolve on 'close', not 'finish': hdiutil is handed this path next
          // and needs the descriptor already released.
          file.on('close', () => {
            if (digest !== null) done(null, { sha512: digest, bytes: received });
          });

          res.pipe(file);
        }
      );

      request.on('error', (err) => done(err));
      request.setTimeout(120000, () => {
        request.destroy(new Error('The download timed out'));
      });
    };

    get(url, redirectsLeft);
  });
}

/** Free space on the volume holding `dir`, or null if it can't be determined. */
function freeBytesFor(dir) {
  try {
    const stats = fs.statfsSync(dir);
    return stats.bavail * stats.bsize;
  } catch {
    return null;
  }
}

/** Extract the .app out of a mounted disk image into `stagingDir`. */
async function stageFromDmg(dmgPath, stagingDir, onProgress) {
  // mkdtemp rather than a pid-derived name: the pid space is small enough to
  // pre-create every candidate, and mkdir(recursive) succeeds on an existing
  // symlink-to-directory.
  const mountParent = await fsp.mkdtemp(path.join(os.tmpdir(), 'redaction-update-mnt-'));
  const mountPoint = path.join(mountParent, 'vol');

  await execFileAsync('/usr/bin/hdiutil', [
    'attach', dmgPath,
    '-nobrowse', '-noautoopen', '-readonly',
    '-mountpoint', mountPoint,
  ]);
  if (onProgress) onProgress(STAGE_PROGRESS.mounted);

  try {
    const entries = await fsp.readdir(mountPoint);
    const apps = entries.filter((name) => name.endsWith('.app'));
    if (apps.length !== 1) {
      throw new Error('The downloaded disk image did not contain exactly one application');
    }

    const stagedApp = path.join(stagingDir, STAGED_APP_NAME);
    // `ditto`, not `cp -R`: it is the only copy that reliably preserves the
    // symlinks and extended attributes inside a framework-bearing .app bundle.
    await execFileAsync('/usr/bin/ditto', [path.join(mountPoint, apps[0]), stagedApp]);
    if (onProgress) onProgress(STAGE_PROGRESS.copied);
    return stagedApp;
  } finally {
    // Detaching can fail transiently while Spotlight still has the volume open.
    for (let attempt = 0; attempt < 3; attempt += 1) {
      try {
        await execFileAsync('/usr/bin/hdiutil', ['detach', mountPoint, '-quiet']);
        break;
      } catch {
        await new Promise((r) => setTimeout(r, 1000));
      }
    }
    await fsp.rm(mountParent, { recursive: true, force: true }).catch(() => {});
  }
}

/** Extract the .app out of a zip archive into `stagingDir`. */
async function stageFromZip(zipPath, stagingDir, onProgress) {
  await execFileAsync('/usr/bin/ditto', ['-x', '-k', zipPath, stagingDir]);
  if (onProgress) onProgress(STAGE_PROGRESS.copied);
  const entries = await fsp.readdir(stagingDir);
  const apps = entries.filter((name) => name.endsWith('.app'));
  if (apps.length !== 1) {
    throw new Error('The downloaded archive did not contain exactly one application');
  }
  const stagedApp = path.join(stagingDir, STAGED_APP_NAME);
  await fsp.rename(path.join(stagingDir, apps[0]), stagedApp);
  return stagedApp;
}

/** Read a single key out of a bundle's Info.plist. */
async function readPlistKey(appPath, key) {
  const { stdout } = await execFileAsync('/usr/libexec/PlistBuddy', [
    '-c', `Print :${key}`,
    path.join(appPath, 'Contents', 'Info.plist'),
  ]);
  return stdout.trim();
}

const readBundleVersion = (appPath) => readPlistKey(appPath, 'CFBundleShortVersionString');
const readBundleId = (appPath) => readPlistKey(appPath, 'CFBundleIdentifier');

/** lstat the program the bundle says it runs. Throws if it names no plain file. */
async function statExecutable(appPath) {
  const name = await readPlistKey(appPath, 'CFBundleExecutable');
  if (!name || name.startsWith('.') || name !== path.basename(name)) throw new Error('No program file');
  return fsp.lstat(path.join(appPath, 'Contents', 'MacOS', name));
}

/**
 * Ask macOS whether every file in the bundle is the one that was signed.
 * About a second for this app (~1 GB, 6,400 files). A check that runs out of
 * time, or could not be started, is 'unknown' rather than 'invalid'.
 * @returns {Promise<'valid' | 'invalid' | 'unknown'>}
 */
async function verifySignature(appPath, timeoutMs) {
  try {
    await execFileAsync('/usr/bin/codesign', ['--verify', '--deep', '--strict', appPath], {
      timeout: timeoutMs, killSignal: 'SIGKILL',
    });
    return 'valid';
  } catch (err) {
    return typeof err.code === 'number' && !err.killed ? 'invalid' : 'unknown';
  }
}

/** The readers judgeBundle() needs, with a time limit for the slow one. */
const bundleReaders = (signatureTimeoutMs) => ({
  readBundleId,
  readBundleVersion,
  statExecutable,
  verifySignature: (appPath) => verifySignature(appPath, signatureTimeoutMs),
});

/**
 * Create the staging folder ourselves: a plain mkdir (it fails if anything is
 * already there), then confirm with lstat that it is a real directory, not a
 * symlink, and is owned by this user. Nobody else can have pre-made it.
 */
async function makeStagingDir(stagingDir) {
  await fsp.mkdir(stagingDir, { mode: 0o700 });
  await fsp.chmod(stagingDir, 0o700); // mkdir's mode is masked by the umask
  const st = await fsp.lstat(stagingDir);
  const uid = typeof process.getuid === 'function' ? process.getuid() : null;
  if (!st.isDirectory() || st.isSymbolicLink() || (uid !== null && st.uid !== uid)) {
    throw new Error('The update folder could not be created safely');
  }
}

/** Path of the marker recording what is currently staged. */
function stagedMarkerPath(appPath) {
  return path.join(path.dirname(appPath), STAGING_DIR_NAME, STAGED_MARKER_NAME);
}

/**
 * Return a previously staged update if it is still usable, else null.
 * Callers that get null should clean the staging directory.
 */
async function readStagedUpdate(appPath, expected) {
  try {
    const raw = await fsp.readFile(stagedMarkerPath(appPath), 'utf8');
    const marker = JSON.parse(raw);
    if (!stagedUpdateIsUsable(marker, expected || {})) return null;
    // The marker is only a claim — confirm the bundle is actually still there.
    // Check the places the installer will use, not the marker's claims.
    const paths = stagingPaths(appPath);
    const uid = typeof process.getuid === 'function' ? process.getuid() : null;
    const trusted = stagingIsTrusted(
      [await fsp.lstat(paths.stagingDir), await fsp.lstat(paths.stagedApp)], uid);
    if (!trusted) return null;
    await fsp.access(path.join(paths.stagedApp, 'Contents', 'Info.plist'));
    await fsp.access(paths.scriptPath);
    return { ...marker, ...paths };
  } catch {
    return null;
  }
}

/**
 * Write the swap script fresh: remove whatever is at the path (a symlink there
 * must not be followed), then create it exclusively.
 */
async function writeSwapScript(scriptPath, text) {
  await fsp.unlink(scriptPath).catch((e) => { if (e.code !== 'ENOENT') throw e; });
  await fsp.writeFile(scriptPath, text, { mode: 0o755, flag: 'wx' });
}

// A swap script waits a minute for the app, and a little longer for others.
const SWAP_LOCK_MAX_MS = 10 * 60 * 1000;

/**
 * Clear the lock of a swap script that was killed (a power cut, say), so the
 * next install is not refused for ever. Called just before starting a script,
 * when no other can be starting: launches are one at a time (macSwap.cjs) and
 * so is the app itself. Removes only the lock folder.
 * @returns {Promise<boolean>} false when a script really is still at work
 */
async function clearStaleSwapLock(stagingDir, now = Date.now()) {
  const lock = path.join(stagingDir, SWAP_LOCK_NAME);
  let made;
  try {
    made = (await fsp.lstat(lock)).mtimeMs;
  } catch {
    return true; // no lock
  }
  if (now - made < SWAP_LOCK_MAX_MS) {
    const pid = Number(await fsp.readFile(path.join(lock, 'pid'), 'utf8').catch(() => ''));
    // No number yet: the script may have made the folder this very moment.
    if (!pid && now - made < 10000) return false;
    try {
      if (pid) {
        process.kill(pid, 0);
        return false;
      }
    } catch {
      // Not running.
    }
  }
  await fsp.rm(lock, { recursive: true, force: true });
  return true;
}

/**
 * Put back an app that an interrupted install left in the staging folder: the
 * fallback in the swap script moves the old app out before the new one in, and
 * a power cut between the two leaves nothing at the installed path. A missing
 * app cannot start itself, so this runs whenever ANY copy starts, for example
 * the one on the disk image. `appPath` is where the update was being installed.
 * @returns {Promise<'nothing' | 'restored' | 'failed'>} 'failed' means the only
 *   copy is still in the staging folder, which must then not be cleared.
 */
async function recoverMissingApp(appPath, expectedBundleId) {
  const { stagingDir, backupPath } = stagingPaths(appPath);
  const statOf = (p) => fsp.lstat(p).catch(() => null);
  if (await statOf(appPath)) return 'nothing';
  const backup = await statOf(backupPath);
  if (!backup) return 'nothing';
  try {
    const uid = typeof process.getuid === 'function' ? process.getuid() : null;
    if (!stagingIsTrusted([await statOf(stagingDir)], uid) || !backup.isDirectory()) return 'failed';
    if ((await readBundleId(backupPath)) !== expectedBundleId) return 'failed';
    if (!isRunnableFile(await statExecutable(backupPath))) return 'failed';
    await fsp.rename(backupPath, appPath);
    return 'restored';
  } catch {
    // A swap script may have finished the job while we were looking.
    return (await statOf(appPath)) ? 'nothing' : 'failed';
  }
}

/**
 * Delete a staging folder. It holds a full copy of the app — around a gigabyte
 * — so this runs whenever the staged content is not reusable.
 * @returns {Promise<boolean>} false if it is still there
 */
async function cleanStagingDir(appPath) {
  const stagingDir = path.join(path.dirname(appPath), STAGING_DIR_NAME);
  return deleteTree(stagingDir).then(() => true, () => false);
}

/**
 * Download and stage an update. Returns the arguments the swap script needs.
 * Throws on any problem; the caller falls back to the manual-download prompt.
 */
async function prepareMacUpdate({
  appPath, version, currentVersion, asset, downloadUrl, tempDir, expectedBundleId, onProgress,
}) {
  const parentDir = path.dirname(appPath);
  const stagingDir = path.join(parentDir, STAGING_DIR_NAME);

  // Both volumes matter: the staged copy lands beside the app, the download
  // lands in the temp dir, and they are not necessarily the same disk.
  for (const dir of new Set([parentDir, tempDir])) {
    const free = freeBytesFor(dir);
    if (free !== null && free < REQUIRED_FREE_BYTES) {
      throw new Error('There is not enough free space on this computer to install the update');
    }
  }

  // Start from clean: a half-finished staging folder from an earlier attempt
  // would leave a stale .app for the swap script to move into place.
  await deleteTree(stagingDir).catch(() => {});
  await makeStagingDir(stagingDir);

  // A private 0700 directory, so the download path is neither predictable nor
  // pre-creatable by another process.
  const downloadDir = await fsp.mkdtemp(path.join(tempDir, 'redaction-update-'));
  const downloadPath = path.join(downloadDir, path.basename(new URL(downloadUrl).pathname));

  try {
    const { sha512, bytes } = await downloadWithHash(downloadUrl, downloadPath, onProgress);

    // FAIL CLOSED. This is the only check that the bytes are the ones the
    // release published, and a manifest missing the field must abort rather
    // than silently install whatever arrived. (It proves integrity, NOT
    // authenticity — see the header of macUpdate.cjs.)
    if (!asset.sha512) {
      throw new Error('The update manifest did not publish a checksum, so it was not installed');
    }
    if (sha512 !== asset.sha512) {
      throw new Error('The downloaded update failed its integrity check');
    }
    if (asset.size && Number(asset.size) !== bytes) {
      throw new Error('The downloaded update was not the expected size');
    }

    const stagedApp = downloadPath.toLowerCase().endsWith('.zip')
      ? await stageFromZip(downloadPath, stagingDir, onProgress)
      : await stageFromDmg(downloadPath, stagingDir, onProgress);

    // Look at what was unpacked before offering it. The bundle's own version
    // may differ from the release's (`mac.bundleShortVersion`, a pre-release
    // tag), so it only has to be newer than the app that is running.
    const { verdict, reason } = await judgeBundle({
      app: stagedApp, bundleId: expectedBundleId, currentVersion,
      ...bundleReaders(STAGING_SIGNATURE_TIMEOUT_MS),
    });
    if (verdict !== 'ok') {
      const err = new Error(`The downloaded update was not usable: ${reason}`);
      if (verdict === 'bad') err.code = UPDATE_REJECTED;
      throw err;
    }
    if (onProgress) onProgress(STAGE_PROGRESS.verified);

    const scriptPath = path.join(stagingDir, 'swap.sh');
    await writeSwapScript(scriptPath, buildSwapScript());

    const staged = {
      version,
      bundleId: expectedBundleId,
      stagedApp,
      scriptPath,
      backupPath: path.join(stagingDir, 'previous.app'),
      stagingDir,
    };
    // Written last: its presence means everything above succeeded, so a
    // relaunch can reuse this instead of downloading half a gigabyte again.
    await fsp.writeFile(stagedMarkerPath(appPath), JSON.stringify(staged, null, 2), 'utf8');
    return staged;
  } catch (err) {
    await deleteTree(stagingDir).catch(() => {});
    throw err;
  } finally {
    await fsp.rm(downloadDir, { recursive: true, force: true }).catch(() => {});
  }
}

module.exports = {
  writeSwapScript,
  prepareMacUpdate,
  readStagedUpdate,
  cleanStagingDir,
  freeBytesFor,
  downloadWithHash,
  stageFromDmg,
  stageFromZip,
  readBundleVersion,
  readBundleId,
  bundleReaders,
  clearStaleSwapLock,
  recoverMissingApp,
  verifySignature,
  UPDATE_REJECTED,
};
