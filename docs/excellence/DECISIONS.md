# Decision log

Reversible choices the coordinator made for Dave. Newest last.

| Date | Decision | Why | How to undo |
|---|---|---|---|
| 25 Dec 2026 | Restore point is a branch (`backup/pre-excellence`), not a tag | Tags starting `v` trigger releases; a branch cannot | Delete the branch |
| 25 Dec 2026 | Worktree agents use the main checkout's `venv` by absolute path | The venv is 1.6 GB and the disk has 23 GB free | n/a |
| 25 Dec 2026 | At most three worktrees at once | Disk space | n/a |
| 25 Dec 2026 | The deny rules from the plan were not present in `.claude/settings.local.json` at start; the hard limits are followed by instruction instead | Only Dave may change permission settings | Dave pastes the rules |
| 25 Dec 2026 | Agent worktrees are cut from the repository's default commit, not the integration branch, so every brief starts with `git merge --ff-only excellence/integration` | Found when wave 1 started at 4470c2a without the plan files | n/a |
| 25 Dec 2026 | `scripts/bench.py` and its baseline move from foundations to Stream J | Streams A to I change output on purpose, so the only meaningful before/after fingerprint is around J's own change | n/a |
| 25 Dec 2026 | De-identify log lists unprocessed files by their name with the entered names stripped (`_safe_stem`), not by a neutral number | Same exposure as every other entry in that log (rule 46 uses the stripped name throughout); a number would not let the teacher tell which file was missed. The automated security review suggested neutral labels; recorded as a known weakness: a classmate's name in a file name is not stripped | Switch the entry text to "Unprocessed file N (.ext)" in `deidentification_service.py` |
| 25 Dec 2026 | Waves 2 and 3 overlap (G and H started while F is still running); up to five worktrees at once | The streams own different files, and free disk held at 13 to 14 GB | n/a |

- **Files prepared again after a review: the old review is never reused.** (security check on the screen fixes) The app cannot yet tell whether a same-named file changed, so "Cancel" on the question now stays on the screen and "Continue" reads the files again. Cost: review choices are lost when the same folder is prepared twice. To reverse: have the engine return each file's size and modified time (or a content hash) from the prepare step, and reuse the review only when they all match. That engine change is on the follow-up list.
- 26 Dec 2026: a PDF changed after its scan is refused at the run, by its contents and not its date (OneDrive can change a date alone). The rest of the folder goes on.
- 26 Dec 2026: "overwrite" keeps the output folder and what is in it. It used to delete the whole folder, the user's own files included. No screen sends it.
- 26 Dec 2026: pictures and scanned pages always get one "look at the pictures" line. The app cannot tell that it failed to read slanted, pale or script writing, so it asks for a look and does not claim to have seen everything.
- 26 Dec 2026: the app is tried out on GitHub's computers, not in a hidden mode on Dave's Mac. It needs no test code inside the app and never takes the screen. Cost: about 15 minutes a run.
- 26 Dec 2026: upside-down pages are reported as not fully checked, and not read. The first version could read them, but the final checks could not, and it could throw away a good reading. To reverse: see rule 97.
- 26 Dec 2026: the language model's guess is ignored when it is made only of form-label words ("Parent/Guardian", "Contact Details"). An organisation the teacher typed in is still offered.
- 26 Dec 2026: a name that may be spelt out letter by letter is reported and left alone, in documents and in pasted text. Guessing would black out ordinary headings.

## Stretch work, 26 Dec 2026

- **Diagnostics export: not built.** "Report this problem" already opens an email with file names and folders taken out, and faults go to a size-limited log on the computer. A second way to do the same thing adds a chance to leak a name.
- **One import style across Python: not done.** Teachers would see no difference, it touches nearly every engine file, and rule 7a depends on which style is used.
- **LibreOffice batch conversion: not done.** LibreOffice cannot run on Dave's Mac during this work, and "produced no PDF" was seen three times without a known cause. One file at a time keeps a failure to one file.
- **Licence: AGPL version 3, chosen by Dave on 26 Dec 2026.** PyMuPDF is under the same licence. The licence and the list of other software now ship inside the app.

## Final engine review, 26 Dec 2026

- **Email addresses, phone numbers and street addresses cut over a line end are offered whole.** Some were missed in every earlier version. Cost: now and then two unrelated lines look like one number, and the teacher can untick it.
- **"Could not be read in full"** replaces "could not be read" for pages, because a stamp or pen stroke does not stop the rest of a page being read. Plain lines, boxes, underlines and strikeouts no longer raise it.
- **"Will Continue" misread from "will continue" still sets a correct file aside.** Dave chose to leave it: the fix would make a safety check ignore something it read. Seen on one page of a 200,000-character document.
- **Text placed outside the edge of a page is not removed.** Nobody sees it and it is rare. Not fixed.
- **A stamp that has a name drawn in it sets the file aside.** The teacher has to delete the stamp in the original first.
- **A redacted PDF keeps links to web addresses and to places in the same document, and nothing else.** Links that open a file, run a script or act on hover are cleared, because any of them can hold a name nobody sees. Layers keep working, but are called "Layer 1", "Layer 2" and so on. Old-style named places inside a document (rare) no longer work as links.
- **A cut email address must end in something addresses end in** (.com, .au and so on). "Room 4 @ the.library" is a place to meet.
- **Superscripts cost time.** A page with a superscript on every line takes about three times as long to search (1.2 seconds against 0.4), because those lines are read more than one way. Ordinary text is read once.
