# Waiting on Dave

Decided on 26 Dec 2026: leave the "Will" check strict; use the AGPL licence; merge into `test` and `main`; skip the Windows hand test; release 2.0.0.

## 1. Try version 2.0.0 on a Windows PC, soon

Version 2.0.0 was released on 26 Dec 2026. Nobody has run its Windows installer by hand, or updated from 1.9.7.

1. On a Windows PC, open https://github.com/mrdavearms/student-doc-redactor/releases/latest, download the `.exe` and run it. Windows will warn you that the maker is unknown. Click "More info", then "Run anyway".
2. Make a test folder with one typed PDF, one scan and one Word file. Use invented names only.
3. Run "Redact documents" on the folder. Open each result. Try to select and copy the text under the black boxes: nothing should come out.
4. Run "De-identify for AI" on the same folder. Open each text file and look for the invented names.
5. Close the app while it is working. It should ask first.

To test the update too, start with a computer that still has 1.9.7 and let the app update itself.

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
