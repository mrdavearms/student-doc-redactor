# CLAUDE.md for the bundle and release scripts (scripts/)

Moved word for word from the repo-level CLAUDE.md in December 2026. Claude Code loads this file
when it works on files in this folder. Rule numbers are the repo-wide ones that code comments
cite ("rule #55"); the repo-level CLAUDE.md has an index of which file holds each rule.

### 72. The Mac Tesseract bundle must be relocated, and the script checks it

Homebrew's `tesseract` binary is not self-contained: it links to
`libtesseract`, leptonica and libarchive by absolute `/opt/homebrew/...` path,
and those pull in about a dozen more (png, jpeg, tiff, webp, sharpyuv, gif,
openjpeg, zstd, lz4, xz, b2). Every release up to and including **v1.9.2**
copied only the binary, so the CI runner's Homebrew paths were baked into the
`.dmg`. On a Mac without Homebrew Tesseract at that exact version, the
dependency check said "Tesseract OCR: Not available", `verify_redaction_ocr`
raised the dyld error, and **every** redaction quarantined every document as
`.UNVERIFIED.pdf` ("0 of 2 documents redacted"). The developer's own Mac hid it,
because its Homebrew happened to have the matching version.

`scripts/bundle-python-mac.sh` now walks `otool -L` recursively from the
binary, copies each non-system dylib into `bundled-tesseract/lib/`, rewrites
every reference (and each dylib's own id) to `@executable_path/lib/<name>`,
deletes leftover `LC_RPATH` entries, and re-signs each file ad hoc —
`install_name_tool` invalidates the signature, and hardened runtime refuses an
invalid one. `@rpath/` references (the webp libraries find libsharpyuv that way)
are resolved against the referencing file's own Homebrew directory.

**The self-check at the end is the part that stops this coming back.** It runs
even when the bundle step is skipped, and fails the build if any bundled file
still references anything outside `/usr/lib`, `/System` or
`@executable_path/lib`, has an rpath, has an invalid signature, or if the binary
will not run. The skip guard requires `lib/` to exist, so a pre-fix bundle is
rebuilt rather than trusted. electron-builder then re-signs every file with the
hardened runtime; loading these dylibs relies on
`com.apple.security.cs.disable-library-validation` in
`desktop/assets/entitlements.mac.plist` — do not remove it.

Check a build with `otool -L` on `bundled-tesseract/tesseract` (only
`@executable_path/lib` and system paths) and
`DYLD_PRINT_LIBRARIES=1 ./bundled-tesseract/tesseract --version`. A dev machine
with Homebrew Tesseract cannot show the bug by running the app, since dyld finds
the Homebrew copies; hiding `/opt/homebrew/Cellar/tesseract` briefly is the only
local reproduction.

The Windows script (`scripts/bundle-python-win.ps1`) already copies every DLL
beside `tesseract.exe`, and Windows looks there first, so it needs none of this.

### 81. The bundled Python is pinned, and both bundle scripts prove the engine starts

`requirements-desktop.txt` only sets minimums, so every release build installed whatever was newest on PyPI that day. By October 2026 that would have been PyMuPDF 2.0, Pillow 13 and Starlette 1.x, all untested, shipped to every user through the auto-updater. Both bundle scripts now install with `-c constraints-desktop.txt`, which pins all 64 packages to the set the 890 tests pass on. To move a version: change it there, install the same set into `venv/`, run the full suite, then do a packaged `--dir` build and launch it. Pillow 13 and Starlette 1.3.1 were moved to deliberately on 24 October 2026. FastAPI is held at **0.141.1**: 0.142.0 made `opentelemetry-api` a required dependency, and 0.143–0.162 were a fortnight of breaking releases; 0.141.1 + Starlette 1.3.1 is a pair FastAPI's own test suite ran.

Check a change to the pins resolves on BOTH platforms before tagging, from the Mac:
```
uv pip compile requirements-desktop.txt -c constraints-desktop.txt --python-version 3.13 --python-platform x86_64-pc-windows-msvc --only-binary :all:
```
(and again with `aarch64-apple-darwin`). Do not use `pip install --dry-run --platform win_amd64` for this: pip still evaluates platform markers against the Mac, so it demands uvloop on Windows and reports a conflict that does not exist.

Both scripts end the Python step with an engine self-check: `import backend.main` plus `spacy.load('en_core_web_lg')`, after the Mac script's stdlib pruning. The Windows script also checks `$LASTEXITCODE` after pip and the model download. `$ErrorActionPreference = "Stop"` does not apply to native programs, so a failed pip install used to carry on and package an incomplete engine.
