# Final report, 25 to 26 December 2026

The approved work is finished. Dave then chose the AGPL licence and approved merging it into `test` and `main`. Nothing has been released. Teachers still have version 1.9.7.

## 1. What changed

- **Look:** every screen uses the Ink and Paper design.
- **Review screen:** each name has one row, not one row for every place it appears.
- **Finish screen:** it says what was checked, what to look at before sharing, and which files were not checked.
- **Put names back:** a new page turns the labels in an AI tool's answer back into real names, on the computer.
- **Privacy:** many places a name or number could stay readable are closed. Numbers and dates written with a long dash were never offered for removal before.
- **False update message:** a failed background check no longer says an update could not be installed.

Pictures: `screenshots/before-and-after.png`, and the screens in `screenshots/before` and `screenshots/after`.

| | Before | After | Why |
|---|---|---|---|
| Reliability | 6 | 8 | Cancel, crashes and force-quits clean up; damaged and locked files are named; the packaged app is used on Mac and Windows on every push |
| Ease of use | 6 | 8 | One row per name, a list of files not checked, plain words, names can be put back into an AI answer |
| Accessibility | 3 | 8 | Automatic accessibility checks on the screens, keyboard use, stronger contrast. No screen reader has been tried |
| Security and privacy | 7.5 | 8.5 | Many hidden places a name could stay are closed. No tool can promise to find every one |
| Looks | 4.5 | 8 | The Ink and Paper design on every screen |
| Speed | 6 | 7.5 | A 10-page scan went from 42.8 to 19.5 seconds, at the cost of about twice the memory |
| Code health | 7 | 7.5 | About three times the engine tests and over four times the screen tests; some engine files are long |

The scores are Claude's own judgement, before and after, on the same scale.

## 2. Proof

GitHub's results on the final code, commit 4a1eb20:

| Check | Result |
|---|---|
| Engine tests, Mac | 2,805 passed, 3 skipped |
| Engine tests, Windows | 2,780 passed, 28 skipped |
| Screen tests, lint and build | Passed |
| Real app used on made-up documents, Mac and Windows | Passed |

`scripts/verify_e2e.py --no-word` passed on this Mac, and failed with `--leak` as it should.

Not tested: the Windows installer, the app updating itself, the changed release steps (they run only on a version tag), real scans, real student documents, a screen reader. No reviewer has looked at the last small number, date and address fixes. They have their own tests.

## 3. Decisions and known weaknesses

Every decision is in `DECISIONS.md`. The main weaknesses:

- No tool finds every name. Teachers still need to look, most of all at scans and handwriting.
- Upside-down pages are reported, not read.
- Two unrelated lines are sometimes offered as one phone number.
- A stamp with a name drawn in it sets the whole file aside.
- On a poor scan, "will" misread as "Will" can set a correct file aside.
- The app once hung on quitting under heavy load. The cause was not found.
- LibreOffice, the program that converts Word files, gave no PDF three times during this work. The cause was not found.

## 4. Waiting on Dave

The exact steps, in order, are in `WAITING-ON-DAVE.md`.

## 5. Try it, release it, undo it

- **Try it:** in the `desktop` folder, run `npm run dev:electron`. This opens a window.
- **Release it:** follow item 1 of `WAITING-ON-DAVE.md`.
- **Undo it before release:** the old version is the branch `backup/pre-excellence`. Undo the merge with new commits, not by rewriting history.
- **Undo it after release:** publish a new, higher version built from the old code. Installed copies do not go back by themselves.

## 6. Best next steps

1. Ask two or three teachers to try it before the full release.
2. Try the main screens with a screen reader.
3. Decide whether to pay for code signing.
