# Claude Instructions

<!-- TEMPLATE: replace every <angle-bracket> placeholder; delete this comment.
     Keep this file short — it is loaded into EVERY session. Pitfalls, rationale
     and conventions that differ from defaults belong here; anything Claude can
     derive from the code (layout, dependency lists) does not. -->

## Project
Finds the owner's scattered todo lists (mostly Google Docs) and consolidates them into one deduplicated list, matching items across lists with text similarity and embeddings; and maps their Google Drive as an interactive graph (first as the folder tree stands, then arranged by similarity of folders and files) so it can be cleaned up. Nothing in Drive is moved, trashed or edited without the owner approving that specific change.

**This repo is code only and is meant to go public; all data lives in the private repo `PeterFriedrich/drive-landscape-data`, cloned at the gitignored `data/raw/private/`.** No file title, folder name, todo text, Drive id or anything else read from Drive goes in a tracked file here — not in code, tests, docs, TODO items, commit messages or PR text. Tests use made-up fixtures. Details: `data/DATA.md`.

Usually run on the owner's Linux work laptop (room to install anything, e.g. torch); this server is tight on disk, so keep heavy dependencies optional.

- **Who it's for:** the owner, whose todo lists and files are scattered across Google Drive.
- **What it answers:** "What do I still have to do, and what in my Drive can be cleaned up?"

## Key Files
- `TODO.md` — living backlog and the source of truth for progress. Read it first; update it as items open and close. Never redo a closed item (`## Done`) without asking. When an item closes, run `python tools/todo_archive.py`, which moves its body to `docs/TODO_archive.md`. **Open items, findings, audits and handoffs were true when written:** reproduce the symptom, look for a later correction, and take a live number from the guard or notebook that produces it.
- `docs/DECISIONS.md` — append-only index of locked decisions: one row + pointer to the doc holding the full reasoning. **Add a row whenever a decision locks.** Check it before re-opening anything that feels "already settled".
- `docs/CHANGE_PIPELINE.md` — the path a change takes, in order: before the PR, the PR, merging, after the merge, and when to stop and ask. **Read before opening your first PR of a session.**
- `docs/TOKEN_EFFICIENCY.md` — context/token hygiene (what NOT to read raw, session-summary archiving) and disk use (scratch intermediates, `df -h /` before a big build). **Read before bulk-reading data or summaries.**
- `docs/DATA_ISSUES.md` — register of defects in data we DON'T control: evidence, what it breaks here, and **whether the publisher has been told**. A finding that never leaves the repo is the standing failure mode; "the artifact exists" is not sent.
- `docs/ASSUMPTIONS.md` — index of the premises a published number rests on that no guard proves: status, rough size if wrong, pointer to the evidence. **Add a row when a number starts resting on something unproven; read it before scoping an audit.** Rows copy no figures.
- `docs/AUDIT_LEDGER.md` — coverage map of executed audit runs. **Add a row when an audit executes; check it before scoping a new one.**
- `data/DATA.md` — data source details, column names, known quirks. **Read before touching any data files. Update if you discover anything new.**
- `docs/REMOTE_VM.md` — **read FIRST in a Claude Code web/remote VM session**: network-policy constraints, environment setup.
- `docs/WEB_CACHE_BUSTING.md` — **read when the project first ships a web page**, or before touching the build step that stamps asset URLs.
- `docs/CLAUDE_WEB.md` — **read before a Claude web research chat**, and when the owner asks what to sync (answer with repo paths, one per line). A PR that changes a synced file (`docs/BRIEF.md`, `docs/SPEC_*.md`, `docs/ARCHITECTURE.md`, `data/DATA.md`) opens its description with "After merge: press Sync in the claude.ai Project." and those paths.
- `docs/COPIER.md` — **read before pulling template changes** (`copier update`) or starting a project from the template.
- `session-summary/` — session handoffs. Run `git fetch` first and pull if `master` is behind, then read only the newest one for your role. Don't bulk-read `session-summary/archive/`.
- `docs/SPEC_phase1_distill.md` — **the current phase**: one document in, items grouped, agent reviews, owner confirms, distilled list out; stack, state files, agent commands, UI. Read before building any of it.
- `docs/SPEC_drive_landscape.md` — what the project produces, the pipeline stages and their status, design notes, open questions. **Read before adding a pipeline stage or starting a research round.**

## Token Efficiency
- **Never `Read` raw data files** (`.geojson`/`.csv`/large `.json`) — inspect via a small python summary instead. See `docs/TOKEN_EFFICIENCY.md`.
- One handoff file per session, 3 live per role: the `/handoff` skill has the naming and archiving rules, and `tests/test_loaded_path.py` enforces the count.

## Session Management
- **At session start, run `gh issue list --state open`.** Automated reports are filed there and nothing else shows them to a session. An unread report is a finding.
- Write the `/handoff` yourself, without being asked, after a big chunk of work or past about 120K tokens; always before `/clear`. A hook reports work that landed after the last handoff; its silence doesn't mean the handoff is good.
- Commit each working unit and push it without asking, in every environment. A cloud VM is reclaimed without warning, and unpushed work is lost (`docs/REMOTE_VM.md`).
- **Work on a feature branch and open a PR; never commit or push to `master` directly** (owner's rule, 2026-10-05 — the first day's commits went straight to master before it was set). One branch per unit of work, branched from fresh `origin/master`; the owner merges. Commits inside the private data repo (`data/raw/private/`) are separate and go straight to its default branch (`main`).
- **No timed PR check-ins** (`send_later`, triggers, `/loop`, `CronCreate`, `ScheduleWakeup`): each one re-sends the whole context. Check the PR at the next real turn. Details: `.claude/skills/steward/SKILL.md`.
- **⚠️ The owner merges PRs mid-session.** Before every push to an existing branch, check whether its PR merged; if it did, start a fresh branch. `.githooks/pre-push` blocks the bad push, but it lets the push through when `gh` or the network fails, and a fresh clone must run `git config core.hooksPath .githooks`. After a merge, confirm with `git merge-base --is-ancestor <sha> origin/master`.
- When compacting, keep: the branch, open PRs and their state, files changed, commands run with their results, and messages awaiting a reply.

## Code Style
- **A decision that protects a number is a test first, prose second.** Write the guard, then the `DECISIONS.md` row cites its ID; a row with nothing to cite is tagged `[unverifiable]`. `scripts/check_decisions_log.py` gates new rows on the merge path.
- Keep processing steps as separate, independently runnable modules in `src/`
- No silent data drops — flag unmatched or missing records explicitly
- <domain-specific invariants, e.g. "Always set CRS explicitly before any area calculation">

## Comments & Scope
- Make the **smallest change that satisfies the request**: no refactor, rename or reformat you weren't asked for, and comments only for a non-obvious *why*. Delete obsolete code rather than leaving it.
- No abstractions for a single use case — inline until there are 3+ call sites. (The `src/` module split is a deliberate architecture choice, not an abstraction to collapse.)
- **Propose the plan first** for: a new module, a change to a data contract or output schema, or anything that changes CI behaviour. Routine edits don't need a proposal.
- These are scope rules, not verification rules: they never relax `no silent data drops`, the guard scripts, or reproducing a bug before fixing it.
