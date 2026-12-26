# Waiting on Dave

Decided on 26 Dec 2026: leave the "Will" check strict; use the AGPL licence; merge into `test` and `main`; skip the Windows hand test.

## 1. Release

1. Choose the version number. 2.0.0 is suggested, because every screen looks different.
2. Tell Claude: "set the version to 2.0.0 and release it".

This publishes to every teacher at once.

The hand test of the Windows installer was skipped, so the first people to run the new installer will be teachers. To do it after all, before releasing:

1. Open https://github.com/mrdavearms/student-doc-redactor/actions/workflows/windows-test-build.yml
2. Click "Run workflow". Leave the branch as `main`. Click the green button.
3. Wait about 15 minutes for a green tick.
4. Click the finished run. Download the installer under "Artifacts".
5. On a Windows PC, unzip the download and run the installer. Windows will warn you that the maker is unknown. Click "More info", then "Run anyway".
6. Make a test folder with one typed PDF, one scan and one Word file. Use invented names only.
7. Run "Redact documents" on the folder. Open each result. Try to select and copy the text under the black boxes: nothing should come out.
8. Run "De-identify for AI" on the same folder. Open each text file and look for the invented names.
9. Close the app while it is working. It should ask first.

## 2. Protect the GitHub project

`main` has no protection today.

1. Open https://github.com/mrdavearms/student-doc-redactor/settings/branches and add a rule for `main`: block force pushes and deletion.
2. Open https://github.com/mrdavearms/student-doc-redactor/settings/rules and add a tag rule for `v*`: only you may create one.
3. Check that two-factor sign-in is on for your GitHub account.

Do NOT turn on "immutable releases". The release is published first and the installers are added afterwards, which that setting would probably block. That is from GitHub's documentation, not tried.

## 3. Decide later

- **Two names in old tests.** Were "Jane Holmes" and "Angela Rogers" real people? They are gone from the current files but are still in the public history.
- **Code signing.** Buying certificates would stop the "unknown maker" warnings. Apple costs about A$149 a year. I have not checked the Windows price.
- **Fixed versions in the build.** The Python download is not checked against a known fingerprint, and the scan reader's version is not fixed. Both change the bundling scripts, which you asked to approve first.
- **Claude's permission rules.** The extra "never do this" rules we discussed are not in `.claude/settings.local.json`.
