# TODO — archive of CLOSED items

Closed work moved out of `TODO.md` so the file that is read at the start of **every** session carries only live work. **Nothing here is a to-do.**

`TODO.md`'s `## Done` section keeps a one-line entry for each of these, so the *never redo a closed item without asking* rule still works by grepping there; this file holds the reasoning behind each one.

Items are verbatim as they were closed, newest-moved first in the order they appeared in `TODO.md`. Line numbers and "next up" markers inside them are historical — do not act on them.

---

- [x] **T-15. Guard tracked files against text from the private repo (owner, 2026-11-30)** — `scripts/check_no_private_data.py` checks only paths, Drive links and file size, never content, so a Doc heading went into TODO.md in #60 and passed every test (removed in #63; still in master's history, and the owner has not yet said whether to scrub it). Plan, approved by the owner: when `data/raw/private/` is present, collect the distinctive strings there (list names in `todo/manifest.json`, headings in each `original.md`, item texts) and fail on any tracked file that contains one. Short or common strings go on an allow-list, so a generic heading does not trip it. CI has no private repo, so the check runs on the laptop and the server only, from pytest and `.githooks/pre-push`; it must say when it skipped. Prove it: plant a heading in a tracked file and the check turns red. Done when the check runs locally on every push and a planted string fails it. **Closed 2026-12-23:** `--text` (pytest) and `--push` (`.githooks/pre-push`, every file version in the pushed commits); allow-list is `guard_allow.txt` in the private repo. A real heading planted in `README.md` was refused by the hook. Its first run found two more strings, in the S14 and S19 handoffs, reworded in the same PR; history is T-16. Not covered: the #60 heading itself is one ordinary word, below the two-word minimum, so this check would not have caught it.

- [x] **Owner runs:** `merge PR #47 (S11 handoff)` — a handoff record; the owner merges · confirm: `gh pr view 47 --json state -q .state` prints MERGED · low · since 2026-11-11

- [x] **Before the repo goes public** — history rewritten and the GitHub repo recreated from it on 2026-10-05; the owner accepted what stays visible (commit author email, `Claude-Session:` lines, names of the data repo and sibling projects) and the repo was made public the same day. `drive-landscape-data` stays private.

- [x] **Guard the public/private split** — `scripts/check_no_private_data.py`, run by `.githooks/pre-commit` and `tests/test_no_private_data.py`; blocks data paths, data-shaped and credential files, large files and Drive links. Verified 2026-10-05 by a deliberate leak the hook refused.
