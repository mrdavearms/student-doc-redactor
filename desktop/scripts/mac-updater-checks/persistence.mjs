/**
 * Checks staged-update persistence — the fix for re-downloading ~570 MB on
 * every launch when a user postpones the restart.
 *
 * Runs against a fake app path in a temp directory, so nothing in
 * /Applications is touched and no bogus update can be clicked.
 */
import { spawnSync } from 'child_process';
import fs from 'fs';
import os from 'os';
import path from 'path';
import { fileURLToPath } from 'url';
import { createRequire } from 'module';

const require = createRequire(import.meta.url);
const HERE = path.dirname(fileURLToPath(import.meta.url));
const ELECTRON_DIR = path.resolve(HERE, '..', '..', 'electron');
const installer = require(path.join(ELECTRON_DIR, 'macUpdateInstaller.cjs'));
const { BUNDLE_ID, STAGING_DIR_NAME } = require(path.join(ELECTRON_DIR, 'macUpdate.cjs'));

const WORK = fs.mkdtempSync(path.join(os.tmpdir(), 'redaction-persistcheck-'));
process.on('exit', () => fs.rmSync(WORK, { recursive: true, force: true }));

let pass = 0, fail = 0;
const check = (label, actual, expected) => {
  if (String(actual) === String(expected)) { console.log(`  PASS  ${label}`); pass++; }
  else { console.log(`  FAIL  ${label} (got '${actual}', wanted '${expected}')`); fail++; }
};

const appPath = path.join(WORK, 'Redaction Tool.app');
const stagingDir = path.join(WORK, STAGING_DIR_NAME);
const stagedApp = path.join(stagingDir, 'staged.app');
const scriptPath = path.join(stagingDir, 'swap.sh');

function stage(marker) {
  fs.rmSync(stagingDir, { recursive: true, force: true });
  fs.mkdirSync(path.join(stagedApp, 'Contents'), { recursive: true });
  fs.writeFileSync(path.join(stagedApp, 'Contents', 'Info.plist'), '<plist/>');
  fs.writeFileSync(scriptPath, '#!/bin/bash\n', { mode: 0o755 });
  fs.writeFileSync(path.join(stagingDir, 'staged.json'), JSON.stringify(marker));
}

const good = {
  version: '9.9.9', bundleId: BUNDLE_ID, stagedApp, scriptPath,
  backupPath: path.join(stagingDir, 'previous.app'), stagingDir,
};

console.log('== A staged update is re-adopted after a relaunch ==');
stage(good);
let got = await installer.readStagedUpdate(appPath, { bundleId: BUNDLE_ID });
check('adopted', got?.version, '9.9.9');
check('points at the staged bundle', got?.stagedApp, stagedApp);

console.log('== Still adopted when the same version is re-offered ==');
got = await installer.readStagedUpdate(appPath, { version: '9.9.9', bundleId: BUNDLE_ID });
check('adopted for matching version', got?.version, '9.9.9');

console.log('== A marker for a DIFFERENT version is not reused ==');
got = await installer.readStagedUpdate(appPath, { version: '9.9.10', bundleId: BUNDLE_ID });
check('rejected', got, 'null');

console.log('== A marker for a different application is not reused ==');
got = await installer.readStagedUpdate(appPath, { bundleId: 'com.someone.else' });
check('rejected', got, 'null');

console.log('== A marker whose staged bundle has vanished is not reused ==');
stage(good);
fs.rmSync(stagedApp, { recursive: true, force: true });
got = await installer.readStagedUpdate(appPath, { bundleId: BUNDLE_ID });
check('rejected (bundle gone)', got, 'null');

console.log('== A marker whose swap script has vanished is not reused ==');
stage(good);
fs.rmSync(scriptPath, { force: true });
got = await installer.readStagedUpdate(appPath, { bundleId: BUNDLE_ID });
check('rejected (script gone)', got, 'null');

console.log('== No staging directory at all ==');
fs.rmSync(stagingDir, { recursive: true, force: true });
got = await installer.readStagedUpdate(appPath, { bundleId: BUNDLE_ID });
check('rejected (nothing staged)', got, 'null');

console.log('== Corrupt marker does not throw ==');
fs.mkdirSync(stagingDir, { recursive: true });
fs.writeFileSync(path.join(stagingDir, 'staged.json'), '{not json');
got = await installer.readStagedUpdate(appPath, { bundleId: BUNDLE_ID });
check('rejected (corrupt)', got, 'null');

console.log('== cleanStagingDir removes the folder ==');
stage(good);
await installer.cleanStagingDir(appPath);
check('staging removed', fs.existsSync(stagingDir), 'false');

console.log('== A lock left by a script that was killed is cleared; a live one is not ==');
const lock = path.join(stagingDir, 'swap.lock');
const lockWith = (pid, ageMs = 0) => {
  stage(good);
  fs.mkdirSync(lock);
  if (pid !== null) fs.writeFileSync(path.join(lock, 'pid'), String(pid));
  const then = new Date(Date.now() - ageMs);
  fs.utimesSync(lock, then, then);
};
const dead = spawnSync('/usr/bin/true').pid;
const HOUR = 60 * 60 * 1000;
stage(good);
check('no lock', await installer.clearStaleSwapLock(stagingDir), 'true');
lockWith(process.pid);
check('script still running', await installer.clearStaleSwapLock(stagingDir), 'false');
check('its lock is left alone', fs.existsSync(lock), 'true');
lockWith(null);
check('made this moment, no number yet', await installer.clearStaleSwapLock(stagingDir), 'false');
lockWith(dead);
check('script is dead', await installer.clearStaleSwapLock(stagingDir), 'true');
check('only the lock is removed', `${fs.existsSync(lock)} ${fs.existsSync(stagedApp)}`, 'false true');
lockWith(process.pid, HOUR);
check('number reused by something else', await installer.clearStaleSwapLock(stagingDir), 'true');

console.log('== An app lost between the two moves is put back at the next launch ==');
const backup = path.join(stagingDir, 'previous.app');
const interrupted = ({ id = BUNDLE_ID, program = true } = {}) => {
  stage(good);
  fs.chmodSync(stagingDir, 0o700);
  fs.rmSync(appPath, { recursive: true, force: true });
  fs.mkdirSync(path.join(backup, 'Contents', 'MacOS'), { recursive: true });
  fs.writeFileSync(path.join(backup, 'Contents', 'Info.plist'), `<?xml version="1.0"?><plist version="1.0"><dict>
    <key>CFBundleIdentifier</key><string>${id}</string>
    <key>CFBundleExecutable</key><string>Redaction Tool</string></dict></plist>`);
  if (program) fs.writeFileSync(path.join(backup, 'Contents', 'MacOS', 'Redaction Tool'), 'x', { mode: 0o755 });
};
interrupted();
check('put back', await installer.recoverMissingApp(appPath, BUNDLE_ID), 'restored');
check('at the installed path', fs.existsSync(path.join(appPath, 'Contents', 'MacOS', 'Redaction Tool')), 'true');
check('nothing to do the second time', await installer.recoverMissingApp(appPath, BUNDLE_ID), 'nothing');
interrupted();
fs.mkdirSync(appPath);
check('an app already there is never replaced', await installer.recoverMissingApp(appPath, BUNDLE_ID), 'nothing');
check('and the backup stays', fs.existsSync(backup), 'true');
interrupted({ id: 'com.someone.else' });
check('a different application is not put there', await installer.recoverMissingApp(appPath, BUNDLE_ID), 'failed');
interrupted({ program: false });
check('nor a copy without its program', await installer.recoverMissingApp(appPath, BUNDLE_ID), 'failed');

console.log(`\npersistence: ${pass} passed, ${fail} failed`);
process.exit(fail === 0 ? 0 : 1);
