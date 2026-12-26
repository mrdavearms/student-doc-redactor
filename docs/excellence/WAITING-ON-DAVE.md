# Waiting on Dave

Everything here needs your hands or your say-so. Do them in this order. Items 1 to 5 are what a release needs.

## 1. Answer one question: a rare correct file set aside

On a poor scan the reader can turn the ordinary word "will" into "Will". If the student is called Will, the last check then sets a correct file aside. The fix would make a safety check ignore something it read. My advice is to leave it.

## 2. Choose a licence

The README says "unlicensed". The app contains PyMuPDF, which is free only under the AGPL licence (your code must be public under the same terms) or a paid one. Your code is already public, so AGPL costs nothing. This is not legal advice.

## 3. Merge the work, without releasing it

Merging does not reach any teacher. Only a version tag does. The Windows test in item 4 needs this step first, because GitHub shows its button only for files on `main`.

Tell Claude: "merge excellence/integration into test, then test into main". Nothing else has been added to either since this work began, so the merge has no conflicts to settle.

## 4. Try the Windows installer by hand

GitHub has already run the real app on Windows with made-up documents. It has not tested the installer itself, or an update from the version teachers have now.

1. Open https://github.com/mrdavearms/student-doc-redactor/actions/workflows/windows-test-build.yml
2. Click "Run workflow". Leave the branch as `main`. Click the green button.
3. Wait about 15 minutes for a green tick.
4. Click the finished run. Download the installer under "Artifacts".
5. On a Windows PC, unzip the download and run the installer. Windows will warn you that the maker is unknown. Click "More info", then "Run anyway".
6. Make a test folder with one typed PDF, one scan and one Word file. Use invented names only.
7. Run "Redact documents" on the folder. Open each result. Try to select and copy the text under the black boxes: nothing should come out.
8. Run "De-identify for AI" on the same folder. Open each text file and look for the invented names.
9. Close the app while it is working. It should ask first.

## 5. Release

1. Choose the version number. I suggest 2.0.0, because every screen looks different.
2. Tell Claude: "set the version to 2.0.0 and release it".

This publishes to every teacher at once.

## 6. Protect the GitHub project

`main` has no protection today.

1. Open https://github.com/mrdavearms/student-doc-redactor/settings/branches and add a rule for `main`: block force pushes and deletion.
2. Open https://github.com/mrdavearms/student-doc-redactor/settings/rules and add a tag rule for `v*`: only you may create one.
3. Check that two-factor sign-in is on for your GitHub account.

Do NOT turn on "immutable releases". The release is published first and the installers are added afterwards, which that setting would probably block. That is from GitHub's documentation, not tried.

## 7. Decide later

- **Two names in old tests.** Were "Jane Holmes" and "Angela Rogers" real people? They are gone from the current files but are still in the public history.
- **Code signing.** Buying certificates would stop the "unknown maker" warnings. Apple costs about A$149 a year. I have not checked the Windows price.
- **Fixed versions in the build.** The Python download is not checked against a known fingerprint, and the scan reader's version is not fixed. Both change the bundling scripts, which you asked to approve first.
- **Claude's permission rules.** The extra "never do this" rules we discussed are not in `.claude/settings.local.json`.
