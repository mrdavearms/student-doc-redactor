# CLAUDE.md for the Electron main process and the updater (desktop/electron/)

Moved word for word from the repo-level CLAUDE.md in December 2026. Claude Code loads this file
when it works on files in this folder. Rule numbers are the repo-wide ones that code comments
cite ("rule #55"); the repo-level CLAUDE.md has an index of which file holds each rule.

### 55. One copy of the app only — and a healthy port does NOT mean the backend is ours

`waitForBackend()` polling `/api/health` proves *something* is on 8765, not that it is the process we just spawned. Two everyday situations put a stranger there: double-clicking the app icon twice, and force-quitting the app (Task Manager / Force Quit) which orphans the Python child. Either way the second `uvicorn` exits 1 on `address already in use` — but only after the orphan has already answered health with 200, so the window opened, and its renderer holds an `API_TOKEN` the live backend rejects: every request 401s.

Four things hold this together, and removing any one restores the trap:
- `app.requestSingleInstanceLock()` gates the whole `ready` path; the loser quits and `second-instance` focuses the running window.
- **`/api/health` answers an HMAC proof, and the token is never sent to an unverified listener.** `waitForBackend` makes a fresh 32-byte nonce per probe and sends only `X-Health-Nonce` (`electron/backendIdentity.cjs`, `healthHeaders`); the backend answers `proof` = HMAC-SHA256(token, nonce) in hex, and `isOwnBackend` compares it with `crypto.timingSafeEqual`. `waitForBackend` resolves ONLY on a correct proof. This replaced `instance_match`, which sent `X-Api-Token` to whatever held the port and believed its "yes": an orphan or impostor received the session token and could simply lie. The endpoint stays unauthenticated and never reads `X-Api-Token`: no proof is a field in the body, never a 401, so rule #35 and the renderer's backend-down poller are untouched (the renderer's `api.health` is a plain `fetch` with no token for the same reason). `proof` is `null` when no token is configured (manual `uvicorn`, pytest) or the nonce is not 64 lowercase hex characters; health still answers `ok` then, so the run-uvicorn-yourself dev workflow works, and only Electron checks the proof, which always sets a token.
- `backendReady` is set only after that check passes. Before it, a backend exit is a **startup** failure: the handler records `backendFailure` and returns instead of showing its own dialog.
- `waitForBackend` checks `backendFailure` on every tick and rejects with it, so the user reads "another copy is already running… restarting your computer will clear it" rather than a generic "engine stopped".

**The identity check is the load-bearing one, and it is not obvious why.** Without it the other three still fail, because they lose a race: uvicorn spends several seconds loading spaCy *before* it touches the port, so the orphan answers health long before our own process gets as far as `address already in use`. `backendReady` is therefore already true when the exit arrives, the exit takes the crashed-mid-session branch, and the user is told "Redaction Engine Stopped" on every launch until they reboot. Verified by force-quitting the packaged `.dmg` and relaunching — a dev-mode test cannot reach this, because dev and packaged spawn different interpreters.

Do not "simplify" the exit handler back into a single unconditional dialog either — it races `waitForBackend` and reports the wrong cause.

**The wait lasts as long as the engine is alive, not a fixed 30 seconds.** The first start after an install or update can take minutes (the operating system scans everything), and a short limit reported a healthy engine as broken. `startupWait.cjs` decides each tick: stop (the user closed the window), fail (our process died), time out (5 minutes) or wait. The window is created first and shows `starting.html` (no script, nothing loaded from anywhere) until `loadApp()`.

**Quitting must actually stop the backend.** `backendProcess.kill()` sends SIGTERM, and uvicorn's default response to that is to wait for in-flight requests (a redaction of a scanned folder runs for minutes) while still holding the port, so the next launch found "another copy". The spawn passes `--timeout-graceful-shutdown 3`, and `stopBackend()` waits for the child's `exit` (SIGKILL after 6s) before the app quits (order in rule 88). The graceful route matters because it runs the backend's `atexit` cleanup of the converted-copy temp folder (rule #66).

**Known open problems (December 2026).** A slow exit under heavy load has been seen and not explained. If the app itself is force-killed, the engine can be left running and block the next launch until it is ended or the computer is restarted; the identity check above stops the new copy trusting it, but does not remove it. Quitting on Windows has never been tested by hand.

### 69. `windowsHide: true` on the backend spawn is load-bearing

`python.exe` is a console-subsystem binary, and a GUI process spawning one
gets a console ALLOCATED for it: a black command window beside the app for its
whole session. Node's default for the option is `false`, so it has to be asked
for. It reads like a redundant option on a spawn that already pipes stdio —
it is not, and piping does not suppress the console. Same category as the
`relative` class in rule #57.


### 75. The macOS menu must keep an Edit menu

`electron/menu.cjs` replaces Electron's default menu, whose View → Reload (Cmd+R / Ctrl+R) wiped the whole wizard and whose Help menu linked to electronjs.org. On macOS it keeps an app menu (About, Hide, Quit), **Edit** (Undo, Redo, Cut, Copy, Paste, Select All) and Window (Minimise, Zoom). The Edit menu looks optional and is not: on a Mac the clipboard shortcuts are delivered through menu items, so removing it silently breaks Cmd+C / Cmd+V in every text field, including the paste pathway's textarea. Both platforms also have a View menu with zoom in, zoom out and actual size, because people with low vision need to enlarge the text. Windows handles the clipboard shortcuts in the text field itself, so its menu is View only, hidden until Alt is pressed (`autoHideMenuBar`). (It once had no menu at all.) Toggle Developer Tools appears only when `!app.isPackaged`. `desktop/tests/menu.test.ts` asserts all of this.

### 80. An engine that fails to start must still be able to find the fix

`setupAutoUpdater()` only runs after `waitForBackend` succeeds. So a release whose Python engine cannot start (a missing or incompatible package) would quit on every launch and never hear about the release that fixes it: its users are stranded until they re-download by hand. `reportStartupFailure()` in `main.cjs` therefore checks GitHub (detect only, `autoDownload` forced off, 15s timeout) before quitting, and when a newer version exists offers "Download the new version", which opens the releases page. The wording and decision live in `electron/startupRescue.cjs` (tested).

The same file's `earlyExitMessage()` fixes the message for that case. Every exit before ready used to report rule #55's "another copy is running… restart your computer", which sends a broken-engine user the wrong way. It now says the engine is damaged only when stderr holds a Python traceback AND no `error while attempting to bind` (uvicorn's port-clash wording, which prints no traceback). Anything else keeps the port message, so rule #55 is unchanged.

Verified 20 Oct 2026 with a packaged copy labelled 1.9.3 whose `fastapi` was removed: it found 1.9.4 on GitHub and offered it, with no download started.

### 83. Electron's browser settings are pinned, not left to defaults

`createWindow()` takes its web preferences from `windowPreferences()` in `windowSettings.cjs` (`sandbox: true`, `contextIsolation: true`, no Node integration, spellcheck off: rule 90), and `session.defaultSession.setPermissionRequestHandler` refuses every permission request except `clipboard-sanitized-write` (the app needs no camera, microphone, location or notifications). That one allowance is load-bearing: `navigator.clipboard.writeText`, behind every Copy button, asks for it, and refusing it rejects the write with "NotAllowedError: Write permission denied". The decision lives in `electron/permissions.cjs` (`isPermissionAllowed`, tested in `permissions.test.ts`). `clipboard-read` stays refused. No permission check handler is set, and none is needed for the write to succeed (checked on Electron 43.8.3). `isAllowedNavigation` compares `url.host` as well as the path for `file:` URLs, so `file://otherhost/...` is refused. The Vite build (not the dev server, which needs inline scripts) injects a Content-Security-Policy meta tag via a `transformIndexHtml` plugin in `vite.config.ts`: scripts and everything else only from the app itself, `connect-src http://127.0.0.1:8765` for the backend, no frames, objects or `<base>`. `style-src` keeps `'unsafe-inline'` because React and framer-motion set inline styles. If a new network call goes anywhere other than 127.0.0.1:8765, it is blocked until the policy is changed on purpose. Verified on a packaged `--dir` build: no policy violations, paste-text clean works end to end, an outside `fetch` is blocked, and quitting frees port 8765. Because the preload is sandboxed it can only require `electron`; a dropped file's path comes from its `getPathForFile` (tested in `preload.test.ts`). Libraries that Vite bundles into the page are `devDependencies`, so they are not packaged a second time: a package the main process needs at run time goes in `dependencies`.

### 88. Closing asks first during a run, and every step of closing is bounded

Quitting stops the engine, so a run in progress is cut off part way through a folder. The renderer reports the start and end of a run (`setRunInProgress`, IPC `set-run-in-progress`; `whileRunInProgress` in `src/lib/finishRun.ts`). While one is going, the close button, Cmd+Q and "Restart & install" all ask (`runGuard.cjs`: "Keep working" or "Quit anyway"). A reloaded or crashed page forgets its run, or the app would ask about a run that no longer exists.

`shutdown.cjs` fixes the order: ask; stop the engine and delete its folder of unredacted copies (rule 66); hand any downloaded Mac update to its installer; quit, forcing the exit after 5 seconds. That timer starts only after the first three, so it cannot cut them short. Pinned by `runGuard.test.ts` and `shutdown.test.ts`.

### 89. The sweep must never delete a running copy's temp folder

The temp folder holds unredacted copies (rule 66), so leftovers must go, but deleting a live one breaks a run. `tempRoot.cjs` writes `owner.pid` into each folder, and the launch sweep leaves a folder whose owner still looks alive (not this process, claimed since the computer started, and a command that looks like the app or Electron; on Windows the command cannot be read, so a live process id is enough). A folder with no owner file is kept until it is an hour old, because another copy may be about to claim it. The engine's `TMPDIR`, `TEMP` and `TMP` point inside the folder, so what it and LibreOffice write there is removed with it. Pinned by `tempRoot.test.ts`.

### 90. The spellchecker stays off

Teachers type names into this app. Chromium's spellchecker on Windows downloads dictionaries from Google, which breaks the promise that nothing goes online. `windowSettings.cjs` turns it off twice: `spellcheck: false` on the window, and `turnOffSpellchecker()` on the session (disabled, no languages, dictionary address pointed at this computer). Pinned by `windowSettings.test.ts`.

### 91. Installing a Mac update must never leave the Mac with no app

The installer runs after the app has gone, where nobody sees it fail.

- A downloaded update is also installed on an ordinary quit (`installStagedUpdateOnQuit`), not only from the button, so a release whose screen is broken cannot strand Mac users. It is not reopened, has a 10 second limit, and skips a version that has failed before.
- Before any swap, `decideRestart` requires a trusted private staging folder, the right bundle id, a **strictly newer** version and a bundle that passes `codesign --verify --deep --strict`. With an ad-hoc signature that proves the bundle is whole, not who made it. A check that could not be run keeps the update for later; a bad one deletes it and blocks that version.
- `updateState.cjs` (`update-state.json` in `userData`) remembers the attempted and failed versions, so a failing release is not downloaded again at every launch. The button can still try it, and a newer release clears the block.
- `macSwap.cjs` starts at most one installer. The script holds a lock folder, refuses while another copy is running from the app, exchanges the two bundles in one step (`renamex_np`), and falls back to two moves with rollback.
- At launch, `reviewLastMacInstall` puts the old app back if an interrupted install left none, **before** anything clears the staging folder.

Pinned by `macSwap.test.ts`, `updateState.test.ts`, `macUpdate.test.ts` and `npm run verify:mac-updater`. **Not proven:** a packaged build in `/Applications` updating itself with this code.

---

### Auto-Update

The app uses `electron-updater` to check for updates on launch. `useUpdater.ts` hook + `UpdateBanner.tsx` component handle the UX. Update metadata (`.yml` and `.blockmap` files) are published alongside installers.

**Platform reality — Windows and macOS take different routes:** Windows (NSIS) auto-updates through electron-updater unsigned; don't disable it. macOS **cannot** use electron-updater's installer: Squirrel.Mac rejects any update whose code signature doesn't match the running app, and an ad-hoc signature has a different fingerprint every build. Adding a `zip` target does not fix that on its own — the signature is the blocker, not the archive format.

So since v1.7.0 macOS **installs updates itself** (`macUpdate.cjs` + `macUpdateInstaller.cjs`) instead of being notify-only: electron-updater still does the *detection*, and we do the download and install. `autoDownload` stays `false` on macOS either way.

**"The Mac build ships only a `.dmg` and electron-updater needs a `.zip`, so Mac users never get updates" is a FALSE ALARM — it has been raised and investigated before (September 2026, v1.9.2).** It reads correctly off the library: `MacUpdater.doDownloadUpdate()` throws `ERR_UPDATER_ZIP_FILE_NOT_FOUND` when the manifest has no `.zip`. But that method only runs when electron-updater downloads, and on macOS it never does: `autoDownload` is `false`, nothing in `main.cjs` calls `autoUpdater.downloadUpdate()`, and the Mac branch of `restart-and-install` returns before `quitAndInstall()`. `update-available` (detection) fires fine from a dmg-only `latest-mac.yml`. Checked then: the live manifest listed the arm64 `.dmg` with a base64 SHA-512, and `verify:mac-updater` passed against it. **Do not "fix" it by adding a `zip` target** — see `pickMacAsset` below for why a zip must not quietly become the install path, and it would not unblock Squirrel.Mac anyway (the signature is the blocker). The only real gap: copies older than v1.7.0 can't self-update and need one manual `.dmg` download.

**Checks:** `cd desktop && npm run verify:mac-updater` — checks over the swap script, the installer I/O and staged-update persistence. Run it after touching either updater module and **after any electron-builder or electron bump** (the installer check reads the live release manifest, so it catches asset-naming changes). It does NOT cover a packaged app replacing itself; do that by hand as below.

**VERIFIED END-TO-END on macOS 26.6.1** (Aug 2026, before the install-on-quit and swap changes in rule 91): a locally-built 1.6.1, ad-hoc signed exactly as CI signs, installed in `/Applications`, self-updated to the genuine published 1.6.2 — real URL, real 568 MB download, real checksum, swap, relaunch. **macOS App Management (TCC) did NOT block the bundle swap** for an ad-hoc-signed app with no `TeamIdentifier`. That was the single biggest risk to this design; it is answered. Re-test if Apple tightens App Management.

The Mac flow, and why each step is the way it is:
1. `update-available` fires → we download the `.dmg` named in `latest-mac.yml` straight from the release URL (`v<version>` tag — see CI/CD).
2. The published **SHA-512 (base64, not hex)** is verified, and **fails closed** — a manifest without the field aborts rather than installing unverified bytes.
3. `hdiutil attach` → **`ditto`** (never `cp -R`, which mangles the symlinks inside framework bundles) → the new `.app` is staged in a hidden folder **beside the installed one**, so the later `mv` is a same-volume rename rather than a gigabyte copy.
4. The staged bundle's **`CFBundleIdentifier`** must match — that is the strict identity gate. Its version must also be strictly newer than the running one, or it is rejected (rule 91). A version that merely differs from the manifest's is only logged, because `mac.bundleShortVersion` or a pre-release tag can legitimately change it.
5. On "Restart & Install", or on an ordinary quit (rule 91), a **detached** bash script waits for the app's PID to exit, then swaps the bundles. It is deliberately NOT `set -e` (that would abort before the rollback), and every path is quoted because the bundle name contains a space.

**What the SHA-512 does and does not prove.** `latest-mac.yml` and the `.dmg` come from the same release over the same channel, so it detects **corruption, not tampering** — anyone who can publish a release can publish a matching hash. There is no signature and no out-of-band trust anchor. Do not describe it as a security control; if you want one, sign the manifest with a key compiled into the app.

**The real safety property is the swap**, and three things enforce it — all were defects first:
- The rollback's exit status **is checked** before anything is deleted. The backup lives *inside* the staging directory, so deleting that directory after a failed rollback left the user with no app at all.
- The script writes a **log and a failure marker** to `userData`. Everything it does happens after the app exits with stdio discarded; without these, a failed swap is invisible and the app silently re-downloads forever.
- `restart-and-install` confirms the staged app and script still exist **before quitting**, and aborts on spawn error. Quitting on a vanished script means the app closes and nothing ever reopens it.

**Failures before the quit fall back to `update-available-manual`** (the old notify-only behaviour). Failures *after* the quit cannot fall back — they are covered by the rollback and the failure marker instead. `selfUpdateBlockedReason()` refuses up front when the app isn't writable, is running from `/Volumes`, or is a dev build.

**An older staged copy is never installed, and `staged.json` is never trusted for paths.** `adoptStagedUpdate()` adopts a staged version only when `isNewerVersion(staged, running)` is true (numeric compare, pre-release below its release), so a leftover older update cannot replace a newer manual install; otherwise the staging folder is deleted. `restart-and-install` asks the pure `decideRestart()` (macUpdate.cjs), which takes every path from `stagingPaths(appPath)` and re-reads `CFBundleIdentifier` off the staged bundle; a refusal deletes the staging folder (except when a check could not be run, which keeps it for later). `swap.sh` is rewritten from `buildSwapScript()` before spawning. The staged bundle always has the fixed name `staged.app` (`STAGED_APP_NAME`), whatever the installed or disk-image name, because the swap script moves it onto the installed path. The staging folder is made with a non-recursive `mkdir` plus an `lstat` check (real directory, owned by this user). It is created mode 0700 with an explicit chmod. At adoption and again immediately before the swap, the staging folder and staged bundle must be real directories owned by the current user and not group/other-writable (`stagingIsTrusted`); otherwise the update is cleaned up and the app falls back to the manual download. `swap.sh` is rewritten by unlink-then-exclusive-create (`writeSwapScript`).

**Staged updates persist across launches.** `staged.json` in the staging folder records what is staged; `adoptStagedUpdate()` re-adopts it at launch. Deleting the folder unconditionally (the original behaviour) made anyone who postponed the restart re-download ~568 MB **on every launch, forever**. A *newer* version arriving while one is staged is **deferred**, not re-staged — re-staging deletes the working update first, so a failed download would lose a perfectly installable one.

**`pickMacAsset` prefers `.dmg` and filters by architecture.** The zip branch has never run in production; if a `zip` target is added later it must not silently become every Mac user's install path on the release that adds it. electron-updater has `filterFilesForArch()` for the same reason — without it, adding an x64 target would hand Intel builds to Apple Silicon users and every check would still pass. Ambiguity returns `null` → manual download.

**Asset names use dash-substitution, NOT percent-encoding.** Verified against a real build: the local artifact is `Redaction Tool-1.6.2-arm64.dmg` but `latest-mac.yml` records `Redaction-Tool-1.6.2-arm64.dmg`. electron-builder rewrites spaces to dashes for the published name and electron-updater matches (`p.replace(/ /g, "-")`); percent-encoding a space would 404.

**No Gatekeeper prompt on update:** macOS only attaches `com.apple.quarantine` to files downloaded by a *browser*. Because the app fetches the update itself, the swapped bundle launches with no security warning. The script does **not** run `xattr -dr` — it was pointless (nothing to strip) while acting as an explicit Gatekeeper bypass, and `/usr/bin/xattr` is a python3 shim that can pop the Command Line Tools installer. This does **not** help first-time installs, which still show the unidentified-developer warning until the app is signed.

**The updater's files, keep in step (changing them needs the owner's say-so):** `electron/main.cjs` (`setupAutoUpdater()`, the install and launch-review functions, IPC) → `electron/macUpdate.cjs`, `electron/macUpdateInstaller.cjs`, `electron/macSwap.cjs`, `electron/updateState.cjs` (macOS install) → `electron/shutdown.cjs` and `electron/runGuard.cjs` (install on quit; ask before restarting mid-run) → `electron/preload.cjs` (`onUpdate*` bridges) → `src/hooks/useUpdater.ts` (state machine + a download-stall watchdog so it never hangs on "Downloading…") → `src/components/UpdateBanner.tsx`, `UpdateCard.tsx`, `AboutModal.tsx` (render `available`/`error` with a Download link). The renderer is deliberately **platform-agnostic**: macOS drives the same `update-available → download-progress → update-downloaded` events Windows does. `quitAndInstall(true, true)` (silent + relaunch): don't revert to no-args; with NSIS `oneClick:false` the no-arg form pops the installer wizard. Windows also installs on an ordinary quit (`autoInstallOnAppQuit`); neither Windows path has been tested by hand.

**The renderer's stall watchdog resets on percent *change*, so progress must keep moving.** The download therefore owns only **0–90%** and the staging steps emit 92/96/98 — a `ditto` of a ~1 GB bundle reports nothing, and on a slow disk it exceeded `DOWNLOAD_STALL_MS` (90s), so a perfectly successful update told the user it had timed out. Below roughly 100 KB/s the download itself still can't advance a whole percent in 90s and correctly falls back to the manual prompt; don't "fix" that by lengthening the watchdog without also making progress finer-grained.

**Restart is blocked mid-run.** Both `UpdateBanner` and `UpdateCard` disable "Restart & install" while the store's `isProcessing` is true, and the main process asks too (rule 88): quitting then would abort the redaction, and the Python backend could still hold port 8765 as the new copy starts (rule #55). The swap script also sleeps 2s before relaunching for the same reason — verified in the end-to-end run, where the relaunched app came up with a healthy backend and no port dialog.

**A failed background check says nothing.** Only a failed download is reported (`updateState.cjs`, `reportDownloadErrors`). Until December 2026 opening the app offline said "Update couldn't be installed" when there was no update. A check the user asked for has its own message in `useUpdater.ts`.

**Where the update UI appears:** a full `UpdateCard` on `mode_selection` (the landing screen) and the `UpdateBanner` everywhere else — never both, since two notices read as two updates. The thin banner alone was easy to scroll past; the machine this was built on had been sitting on v1.5.0 while v1.6.2 was current. Only ACTIONABLE states get the card; "you're up to date" stays in the quiet banner, or the prominent slot trains people to ignore it.

### 92. The engine watches the app and ends itself when the app has gone

A normal quit stops the engine (rule 55 and `shutdown.cjs`). A force-kill or a crash stops nothing: the engine kept port 8765, with the documents' text in memory, and the next launch failed. `main.cjs` passes `REDACTION_PARENT_PID`; `backend/parent_watch.py` watches it from before the slow imports, asks uvicorn to stop, and ends the process after 6 seconds if it has not. Without the variable (manual uvicorn, pytest) nothing is watched. The Windows half is tested with stand-in system calls, and with real processes only on GitHub's Windows machine. Pinned by `tests/test_parent_watch.py`.
