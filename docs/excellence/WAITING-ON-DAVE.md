# Waiting on Dave

Nothing here blocks the build. Steps are filled in as the work shows what is needed.

1. **Permission settings.** The deny rules from the plan are not in `.claude/settings.local.json`. Paste them when convenient.
2. **Windows hand test.** After the build: run the manual "Windows test build" workflow, install the artifact on a Windows PC, run one redact and one de-identify on made-up files. (Exact steps to be written at the end.)
3. **GitHub settings.** Protect `main`, add a rule for `v*` tags, confirm two-factor sign-in. Do NOT turn on immutable releases: the workflow publishes the release first and adds the installers afterwards, which that setting would probably block (from GitHub's documentation, not tried).
4. **Code-signing certificates.** Decide whether to buy (Apple Developer Program, about A$149 a year; Windows signing price not checked).
5. **Licence.** The README says "unlicensed"; the app bundles PyMuPDF (AGPL). Choose a licence.
6. **Test names.** Were "Jane Holmes" and "Angela Rogers" (formerly in `tests/test_widget_redaction.py`) real people? If yes, decide about the public git history.
7. **Release.** Review the branch, merge to `test` then `main`, bump the version, tag.
8. **Disk space.** `desktop/release` holds 6.6 GB of old builds you may delete.
