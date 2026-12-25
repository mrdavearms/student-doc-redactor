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
