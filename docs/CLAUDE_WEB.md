# CLAUDE_WEB — giving a Claude web chat the project, and getting rows back

**Read when:** starting a research chat in claude.ai about this project, or
setting up its claude.ai Project.

Claude web sees only what it is given. The brief, `scripts/make_brief.py`, is
built from `CLAUDE.md`, `docs/SCOPE.md`, `docs/DECISIONS.md`, `TODO.md`,
`docs/DATA_ISSUES.md` and the requirements files, so the "my situation" block
is never re-typed by hand and cannot silently go stale. It ends with a required
reply format whose tables map onto `TODO.md` / `DECISIONS.md` rows.

**"What do I sync?" is answered with paths.** The owner ticks files in the
claude.ai Project's GitHub picker, so a session replies with the repo-relative
paths to tick, one per line, before anything else — not file copies, uploads
or descriptions:

```
docs/BRIEF.md
docs/SPEC_<name>.md
data/DATA.md
```

The picker shows only what is on the **default branch**: flag any path still
in an unmerged PR ("after merging #N"), or the owner goes looking for a file
that isn't there yet.

## Sync the brief into a claude.ai Project

1. Commit the brief once: `python scripts/make_brief.py --write`.
   From then on `tests/test_brief.py` fails the merge gate whenever
   `docs/BRIEF.md` no longer matches its sources; the fix is to re-run
   `--write` in the same PR.
2. In claude.ai, use a **private** Project (the GitHub integration is not
   offered on a shared one) and add the repo from GitHub. Tick the paths of
   the **synced set** below. This works for a private repo too (the owner's,
   2026-10-05). Add `CLAUDE.md` or `TODO.md` in full only if the
   project's capacity allows — the brief already summarises both.
3. ⚠️ **The sync is manual.** claude.ai fetches the files when you press
   **Sync now**, not on push. A green merge gate means the *repo's* files are
   current, not the Project's copy. Press Sync before each research chat.

### The synced set

The brief is a generated summary; it does not carry the spec itself. The spec
docs sync as they are — they are the real thing, not a summary:

- `docs/BRIEF.md` — generated, always
- `docs/SPEC_*.md` — each one, once written
- `docs/ARCHITECTURE.md` — once written
- `data/DATA.md` — the data sources and their quirks

In git pathspec form (the handoff skill uses this exact list):
`docs/BRIEF.md 'docs/SPEC_*.md' docs/ARCHITECTURE.md data/DATA.md`. A project that syncs
another file adds it in three places together: here, the handoff skill's
command (`.claude/skills/handoff/SKILL.md` §"Claude web sync check"), and the
claude.ai Project.

### Knowing when to press Sync

Claude web has no hooks, so the reminder comes from the Claude Code side, at
the two points the owner already reads:

- **A PR that changes a synced file opens its description with**
  "**After merge: press Sync in the claude.ai Project.**" followed by the
  changed synced paths, one per line. claude.ai reads master, so merge is the
  moment it goes stale.
- **`/handoff` checks** whether a synced file changed on master since the
  previous handoff, and if so makes that the first Next Step, with the paths.

The integration reads file contents only — no history, PRs or issues. A
research chat that needs one of those gets it pasted.

## Fallback: paste it

Only if the GitHub integration fails for a repo. It was reported to
authenticate and then 404 on private repos (anthropics/claude-code #98050,
open as of 2026-09-29), but the owner synced a private repo through it on
2026-10-05, so try the picker first. If it fails, don't commit
`docs/BRIEF.md`; instead run

```bash
python scripts/make_brief.py | xclip -selection clipboard   # or: > /tmp/brief.md
```

and paste it at the top of the chat. With no committed file, the staleness
test skips itself.

## Before each research round

- Update `docs/SCOPE.md` if an idea was turned down since the last round.
- **A Research-mode run may not read the Project's synced files.** One
  (edmonton-open-data-landscape, 2026-12-06) looked for the brief in the
  connected Google Drive, found nothing, and worked only from the prompt.
  Whether that always happens is unconfirmed. For a Research run, paste the
  brief's constraints, or all of `docs/BRIEF.md`, into the prompt, and ask
  the reply to name the project files it read.
- Keep the brief's reply-format section in the prompt (it is in the brief;
  if the prompt is written separately, say "end with the brief's reply format").
- File the reply outside the repo first (on the owner's server,
  `/home/opc/research/<repo>/`), then triage its
  tables into `TODO.md` / `docs/DECISIONS.md` by hand. A parser for them
  (`ingest_reply.py`) is deferred until three rounds have used the format —
  `docs/FINDINGS_harvest.md` §"D (spec sheet): recommendation".
