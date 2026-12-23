---
name: handoff
description: Write a session state document so work can resume in a fresh session without context loss.
---

# Role
You are a Senior Technical Lead. Create a comprehensive "Session State & Handoff" document from our current conversation.

# Objective
Write a Markdown file to ./session-summary/ detailed enough that a fresh Claude session could read ONLY this file and immediately resume. One file per session, never appended to another session's file (a /clear starts a new session); if this session already wrote one, append to it. Name it `YYYY-MM-DD_HHMM.md`, the date and time in UTC when the handoff is written (`date -u +%F_%H%M`), so name order is time order. Put the session number in the header line (e.g. `(S27)`): prose cites handoffs by it. A second session on a worktree (`<repo>-<role>`) ends the file name with `-<role>` (e.g. `2026-12-21_1430-report.md`); archive only your own role's oldest handoff. Migration: if today already has an older-style `_S<n>` file, append to it once more and switch the next day, because an HHMM name sorts before an `_S` name of the same day.

# When to run it
Don't wait to be asked. Write the handoff yourself, at a stopping point and never in the
middle of a task, when either is true:
- **You finished a big chunk**: a PR opened or merged, a feature or an audit done, or work
  that now waits on the owner. They may walk away here. A quick answer or a small edit
  that its commit already records doesn't count.
- **The conversation passes about 120K tokens**, or a context-watch message says so.

Commit it the way this repo commits handoffs, and carry on if there is more to do. If
another big chunk lands afterwards, update the same file before you end that turn. Then
say in one line that the handoff is written and `/clear` is safe. Coming back to a
session idle for over an hour reloads its whole context just to write this file
(`docs/FINDINGS_handoff_timing.md` in the template repo).

# Guidelines
- Be specific: not "fixed the bug" but "fixed NullReference in auth.ts by initializing user object"
- Include exact file paths, commands, variable names
- Capture gotchas and environment quirks
- Next steps must be executable tasks
- If a section has nothing, say so — a gap is better than plausible-sounding fiction

# Recording the model + effort (§0)
Open every handoff with the model and effort level that produced the work. It
tells the next session (and the owner) how hard to re-check what it is reading —
a weaker or lower-effort session's output warrants a closer review pass, and
that judgement is impossible to make after the fact if nobody wrote it down.

How to fill it in, in order of reliability:
- **Effort — verifiable.** `echo "$CLAUDE_EFFORT"` (e.g. `high`). Run it; do
  not recall it. If the variable is empty, write "not exposed", not a guess.
- **Model — from the session's own context**, e.g. "Sonnet 5
  (`claude-sonnet-5`)". There is no on-disk record to check this against.
- ⚠️ **A mid-session `/model` switch may not be reflected in the running
  context.** If the model was changed part-way (or you are unsure), say so and
  attribute per phase — "built under Sonnet 5, reviewed under Opus 5" — rather
  than printing one confident name over work two different models did. This
  is not hypothetical: it happened 2026-08-06, and the review that followed
  the switch found a live regression the building session had shipped.
- If work spanned models, note **which parts** each did. That is the whole
  point of the section.

# Claude web sync check
Only if `docs/BRIEF.md` exists (the project syncs into a claude.ai Project —
`docs/CLAUDE_WEB.md`). The Project's copy refreshes only when the owner presses
Sync, and nothing on the web side can notice it is stale. Run:

```bash
last=$(git log -1 --format=%H -- session-summary/)
git fetch -q origin && git log --oneline ${last:+$last..}origin/master -- docs/BRIEF.md 'docs/SPEC_*.md' docs/ARCHITECTURE.md data/DATA.md
```

Any output → Next Steps item 1 is "**Press Sync in the claude.ai Project**",
followed by the changed repo paths, one per line (the owner ticks paths, not
descriptions). Also if this session's still-open PR changes
one: "after merging #N". No output → say nothing about it.

# Output Format

## 0. Session Metadata
- **Model:** <e.g. Opus 5 (`claude-opus-5`)> — note per-phase if it changed mid-session
- **Effort:** <value of `$CLAUDE_EFFORT`, checked not recalled>
- **Date / session #:** <e.g. 2026-08-06, S96>

## 1. Goal
- High-level goal of the project
- What this session specifically tried to achieve

## 2. Current State
### ✅ Completed
### ⚠️ In Progress (where exactly did we stop?)
### ❌ Blocking Issues (paste relevant errors/logs)

## 3. Technical Learnings
- Discoveries made this session
- Important file locations

## 4. Next Steps (prioritized)
1. Exact first action for next session
2. ...

## 5. Restoration Procedure
- How to get the environment running again
