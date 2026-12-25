# COPIER — how template changes reach this project

**Read when:** starting a new project from the template, pulling template
changes into a project, or connecting a project that was made before copier.

The template (`PeterFriedrich/cc-data-project-template`) is canonical for the
workflow apparatus. [copier](https://copier.readthedocs.io) records in
`.copier-answers.yml` which template commit a project was last brought up to;
`copier update` then applies only what changed in the template since, as a
three-way merge. A project's own edits survive (renaming "the owner", adding a
Key Files line); a line changed on both sides comes back as a conflict, never a
silent overwrite.

What a project never receives (`copier.yml`): the template's own handoffs,
findings docs and brief. Its ledgers (`TODO.md`, `docs/DECISIONS.md`,
`docs/TODO_archive.md`, `docs/AUDIT_LEDGER.md`) arrive as empty skeletons. `README.md`, `docs/SCOPE.md`
and `data/DATA.md` are written once and never touched by an update.

## New project

```bash
pipx install copier   # once per machine; or: python3 -m pip install --user copier (Python >= 3.9)
gh repo create PeterFriedrich/<new-project> --public --clone   # or --private
cd <new-project>
copier copy --trust gh:PeterFriedrich/cc-data-project-template .
./bootstrap.sh
git add -A && git commit -m "Start from cc-data-project-template"
git push -u origin master
# Public repos: make the `test` workflow a real merge gate (copier can't carry repo settings).
gh api -X PUT repos/PeterFriedrich/<new-project>/branches/master/protection --input - <<'JSON'
{"required_status_checks":{"strict":false,"contexts":["test"]},"enforce_admins":false,
 "required_pull_request_reviews":null,"restrictions":null,"allow_force_pushes":false,"allow_deletions":false}
JSON
```

Branch protection requires the `test` check, the job in `.github/workflows/tests.yml`.
Without it a PR can merge while CI is red. It leaves admin override on, so the owner can
still merge past a broken check, and doesn't require the branch to be up to date, since
PRs merge within minutes of each other. If the job is renamed, update the required check
too, or every PR waits on a check that never reports. GitHub's free plan has no branch
protection for private repos, so skip this step there.

⚠️ **A workflow that pushes to `master` itself** (a scheduled data refresh that commits
its output) is blocked by a required check, because its commit has no passing `test`
yet. Before turning protection on, have it push with a fine-grained token of an admin
(`enforce_admins: false` lets an admin's push through), not `GITHUB_TOKEN`.
`edmonton-tax-viz` does this with a `HEARTBEAT_TOKEN` secret (its `docs/RUNBOOK.md`).
A token push, unlike `GITHUB_TOKEN`, does trigger workflows, so the commit must stage
only data paths that the deploy workflow ignores, or each refresh redeploys itself.
The other way out is to let that push be the deploy: `edmonton-civic-map` dropped the deploy
step from `refresh.yml`, so its token push starts `pages.yml` once (refresh run 42525589251,
2026-11-08, pushed 8476956 past the required `test` check; pages run 42526187824).

Then answer `docs/CHANGE_PIPELINE.md` §"This project's fit" for the new project.

Use this instead of GitHub's "Use this template": that copies the template
repo's own backlog, decisions and handoffs, and records nothing to update from.

## Pull template changes

On a clean branch:

```bash
copier update --trust --defaults
git status          # conflicts are marked in-file: <<<<<<< before updating
```

Resolve conflicts in favour of the project's own content unless the template
change is the point; run the tests; commit with the new `_commit` in the
message; open a PR. `--trust` lets the template run tasks and extensions; it
has none today, so the flag only matters once it does — and it is the owner's
own repo.

⚠️ **The template is deliberately untagged.** Copier updates to the newest
*tag* when any exist, and to the default branch's HEAD when none do. A tag
would turn every template change that forgot a new tag into one that silently
never arrives. Leave it untagged; copier's "No git tags found in template;
using HEAD as ref" warning is expected (`copier/_vcs.py` `get_latest_tag`).

## When the session-start notice appears

`scripts/template_drift.py` runs at every session start (`.claude/settings.json`)
and says "Template update available: N file(s) …" when template files that
reach this project changed since `_commit`. It is silent when the project is
current, and silent when it can't check (no network, local `_src_path`) — so
silence is not proof of being current.

The notice is information, not an instruction. **Template updates are
evaluated, not applied blindly:**

1. Tell the owner; don't run the update unasked or mid-way through other work.
2. Read the compare link in the notice. For each change, decide: take it,
   adapt it, or decline it — the template is generic, this project may have
   a reason to differ.
3. On a clean branch, run **Pull template changes** above. Before committing,
   revert the hunks you decline (`git checkout -p`). A declined change is not
   re-offered: the next update starts from the new `_commit`, so it stays
   declined. Record a substantive decline in `docs/DECISIONS.md`.
4. If the update adds or changes rows in `docs/CHANGE_PIPELINE.md` §"This
   project's fit", answer those rows for this project before committing:
   `adopted`, `later: <trigger>`, `no: <reason>` or `n/a`. Keep earlier
   answers.
   ⚠️ **Expect the whole table to come back as one conflict block**: your
   answered rows on one side, the template's `not evaluated` rows on the
   other (seen in a dry run on `edmonton-civic-map`, 2026-10-19). Taking
   either side whole loses data silently: all your answers, or the new rows.
   Start from the template's side, copy each earlier answer back by its Step
   name, then answer the rows still `not evaluated`. Check that no row from
   either side went missing, then remove the markers. A row the template
   dropped goes too: "Sync note for claude.ai-synced files" (2026-12-24). If
   that is the only change, keep your side whole and delete that row.
   `scripts/check_fit_table.py` (in CI) fails on a leftover marker, a missing
   or repeated step, an empty answer, or, on a PR, an answer the base branch
   had that is now `not evaluated`. Run it locally before committing with
   `--base HEAD`.
5. Run the tests, commit, open a PR listing what was taken, what declined,
   and the new fit answers.

## Connect a project made before copier

A project created from the template by hand has no `.copier-answers.yml`, so
copier doesn't know what it started from. Once:

1. Find the template commit it was made from: compare its first commit's copy
   of template files (`bootstrap.sh`, `CLAUDE.md`, `scripts/*.py`) with the
   template's history (`cmp` against `git show <sha>:<file>`). The earliest
   template commit whose files all match is the one.
2. Write `.copier-answers.yml`:
   ```yaml
   _commit: <that sha>
   _src_path: gh:PeterFriedrich/cc-data-project-template
   ```
   and commit it on its own.
3. Run **Pull template changes** above.

Dry-run 2026-09-29 on a clone of `alberta-regional-viz` (made from `bf5f568`):
the update brought in the steward skill, the cache-busting doc, rule 8 of
`TOKEN_EFFICIENCY.md` and the Claude web brief; left its `TODO.md`,
`DECISIONS.md` and `README.md` alone; kept its "Peter" edits; and conflicted on
one `CLAUDE.md` line both sides had changed.

**Not a copier project:** `edmonton-tax-viz` is where the template was
extracted *from*, and its owned files are deliberately its own (e.g.
`edmonton-audit` in place of `project-audit`). Every update would conflict.
Changes reach it by a session reading the template's PR diff and porting what
fits.

## What an update does to a missing or dropped file

Tested 2026-12-21 on copier 9.18.2, in throwaway projects made from this template.

| Case | What `copier update` does |
|---|---|
| The project deleted the file | It stays deleted, without a conflict, even if the template changed it |
| The same, but the file is under `_skip_if_exists` in `copier.yml` | It comes back in full |
| The template adds the file to `_exclude` for everyone | The project's copy is kept |
| ⚠️ The template deletes the file | The project's copy is deleted, local edits included |
| ⚠️ A `copier.yml` question excludes the file, and the project picks that answer | The project's copy is deleted, local edits included |

The two ⚠️ cases exit 0 and printed no warning. After an update, read
`git status` for deletions before committing. To retire a template file that
projects may have edited, exclude it rather than delete it.

## Leaving pieces out

There are no preset sizes: a lighter template saves a small project little
(DECISIONS 2026-12-23). To drop a piece, delete its files and make the edits below in
the same commit. The guards won't catch a leftover pointer; the citation guard only
warns about a missing doc.

| Piece | Delete | Also edit |
|---|---|---|
| Audits | `.claude/skills/project-audit/`, `docs/AUDIT_LEDGER.md` | `CLAUDE.md` |
| Claude web brief | `docs/CLAUDE_WEB.md`, `scripts/make_brief.py`, `tests/test_brief.py` | `CLAUDE.md` |
| One doc: cache busting, data issues, remote VM | `docs/WEB_CACHE_BUSTING.md`, `docs/DATA_ISSUES.md`, `docs/REMOTE_VM.md` | `CLAUDE.md` |
| Assumptions index | `docs/ASSUMPTIONS.md`, `scripts/check_assumptions.py`, `tests/test_check_assumptions.py` | `CLAUDE.md`, the `project-audit` skill, its step in `tests.yml`, `bootstrap.sh`. The doc comes back on every update; delete it again |

**Keep:** `tests/`, `check_decisions_log.py` (two other guards import it),
`check_fit_table.py` (`check_pr_body.py` imports it),
`check_private_data.py` (`pre-push` calls it; it is off until a project turns it on), and
`template_drift.py` (without it nothing says the template moved). For any other file,
the full list of what breaks is in the template repo's T-30 findings.

## A repo that isn't a data project

A web app, a static site or a service doesn't use copier. The data skeleton
(`data/DATA.md`, `DATA_ISSUES`, `ASSUMPTIONS`, the audit ledger, the brief, the
fit table) is most of what copier writes, so a project would delete it. A partial
`.copier-answers.yml` doesn't help: `template_drift.py` would report every template
file not excluded, which is nearly all of them, and the notice gets skimmed.

Instead, copy the pieces that fit by hand and treat them as forks:

1. Take what fits. The usual set is the `handoff` skill, `scripts/handoff_gap.py`
   with only its two hooks in `.claude/settings.json`, and later
   `.githooks/pre-push`, `docs/DECISIONS.md` + `scripts/check_decisions_log.py`
   and a `tests.yml` of the project's own. Leave out `template_drift.py` (it
   needs the answers file and says nothing without it).
2. Edit what assumes this template's layout: `SUBSTANTIVE` in
   `handoff_gap.py` (the paths that count as work), and `master` in
   `handoff_gap.py`, `.githooks/pre-push` and `tests.yml` if the trunk is
   `main`. Each fails silent when wrong, so a check that looks healthy is
   checking nothing.
3. Record the template commit copied from, so a later session can diff
   against it.
4. A fix that would help every project goes back as a message to the
   `template` session; the owner decides whether it is upstreamed.

Done this way 2026-10-30: `landing_page` (b80ec62, from `31bd28d`) and
`regenx_app_refactor` (Nitrolytics PR #3).

## Keep private data out of a public repo

For a public code repo whose private data is a separate private repo cloned at a
gitignored folder. The check compares each commit, commit message and push with that
clone, its history included, and refuses a match. To switch it on:

1. In the private repo, add `leak_terms.txt`: one name per line (institutions, account
   nicknames, account numbers written with dashes). An empty list refuses everything.
2. Add `private-data-check.json` to the public repo:
   `{"private_dir": "data/raw/private", "private_repo": "owner/name-data"}`
3. Run `python3 scripts/check_private_data.py --history` once. It reads every commit, so
   it finds what is already public.
4. Commit and push. From then on, a machine without the private clone can't push.
5. Merge the trunk into every open branch and worktree. ⚠️ Git runs the hooks of the
   branch that is checked out, so a branch older than these hooks isn't checked at all.

What it can't catch is in the script's docstring. It doesn't see PR titles, bodies or
comments.
