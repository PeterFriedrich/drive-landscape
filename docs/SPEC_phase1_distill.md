# SPEC — Phase 1: distil one document

Status: **proposal**, 2026-10-05. Nothing here is locked; §9 lists what the
owner has to decide. Numbers marked *target* are goals, not measurements.
Examples are made up. Parent spec: `docs/SPEC_drive_landscape.md` — this phase
comes before its Drive-graph stages.

## 1. What phase 1 delivers

Put **one document** in — a long todo list, or a scattered doc where only some
sections are todo-related — and get out **a new, shorter list**: the distilled
version of the old one.

1. **Ingest.** The document becomes ordered blocks; each block is a todo item,
   or prose, or a heading.
2. **Group.** Items are sorted into groups by what they are about.
3. **Review.** An agent (a Claude Code session) works through the groups:
   names them, merges, splits, drafts the distilled wording, and marks what it
   is unsure of.
4. **Confirm.** The owner checks the result in a small local UI and confirms,
   fixes or rejects.
5. **Export.** A new list is written, each entry citing the old items it
   replaces.

"Grouped by sentiment" is read here as **grouped by meaning / theme**, not by
positive-or-negative mood (owner, 2026-10-05; §9, question 1).

**Not in phase 1:** matching across documents, the Drive inventory and graph,
Drive clean-up, writing back to Google Docs or Reminders, more than one user.

## 2. Principles

- **Local and light.** Runs on an old laptop, offline once installed. No
  torch, no database server, no vector database, no Node build, no pandas.
- **The agent does the judgement; the algorithm only proposes.** With an agent
  in the loop, embeddings need to be good enough to put likely-related items
  next to each other — not good enough to be trusted alone.
- **Files are the interface.** State is plain text files in the private data
  repo. The agent's commands and the owner's UI are two front ends over the
  same functions and the same files.
- **Every item is accounted for.** At any moment each source item is exactly
  one of: in a group, kept on its own, dropped with a reason, or undecided. The
  export states how many are still undecided.
- **Nothing private in this repo** (`data/DATA.md`).

## 3. Stack

| Layer | Choice | Why | Rejected |
|---|---|---|---|
| Language | Python 3.12, standard library first | already the repo's language | — |
| Text → items | `pdfplumber` for Reminders PDFs (exists); a Markdown / plain-text reader written here | no new dependency for the common case | pandoc, unstructured — heavy |
| Word similarity | TF-IDF, 1–2-grams (`scikit-learn`) | instant; catches shared rare words and names | — |
| Meaning similarity | **`BAAI/bge-small-en-v1.5` run locally through `fastembed`** (ONNX Runtime, no torch; fastembed downloads a quantised copy, about 65 MB) | the owner's choice, 2026-10-05: the same setup as `edmonton-open-data-landscape`, so results and code carry over; no need to go to a minimum-size model | `model2vec` static embeddings — smaller, but a second setup to learn for no stated need; `sentence-transformers` — needs torch |
| Neighbours | brute-force cosine in `numpy` | a few thousand items is a few million multiplications | FAISS, a vector database |
| Grouping | `scikit-learn` agglomerative clustering with a distance cut, at two levels (§5) | no group count to guess; leaves loners alone | k-means (needs k, forces every item into a group) |
| State | JSON Lines files + an append-only decision log (§6) | diffable in git, safe for agent and owner to write at once, gives undo | SQLite — binary, not diffable |
| Agent interface | a command-line tool with `--json` output, plus a project skill describing the routine | every Claude Code session can already run a command | an MCP server — more to run, nothing gained yet |
| Owner UI | one static HTML page with plain JavaScript, served by a small standard-library server on `127.0.0.1` | no framework to install; also works from the server over an SSH tunnel | Streamlit (large install, awkward for regrouping); a hosted Claude artifact (the text would leave the machine) |

New dependencies: `numpy`, `scikit-learn`, `fastembed` (which brings
`onnxruntime`). *Target:* under 1 GB of memory, and a 1,500-item document
grouped in a few minutes at most on the laptop. **Measured on the laptop,
2026-10-05** (`src/embed.py`, the real list: 1,355 items, median 63
characters): 25 seconds, 54 items a second, 310 MB peak memory; the install
added 178 MB to `.venv` and the model 65 MB to the cache. With fastembed's
default batch of 256 in list order the same run took 104–123 seconds and
1.3 GB, because a batch is padded to its longest text; sorting by length and
batching 32 gives the same vectors (cosine 1.0 against the default run). The
laptop was busy during the runs, so read the times as rough. On the server
(4 ARM cores) the other project timed 1,400 texts of about 60 characters at
7.8 seconds, roughly 180 a second; its earlier 4 minutes for 920 texts came
from long descriptions at the 512-token cut. Vectors are cached per document, so
the cost is paid once per document, not per session.

Setup, copied from `edmonton-open-data-landscape` so the two match:

- `fastembed==0.8.1` (it brought `onnxruntime` 1.30.0 there); model name
  `BAAI/bge-small-en-v1.5`, which fastembed maps to a quantised file by default;
  384 dimensions. One difference from that project: texts are sorted by
  length and embedded in batches of 32 (see the measurement above); the
  vectors are the same.
- `cache_dir` set to `~/.cache/fastembed` — fastembed's own default is a
  temporary directory that can be wiped. The same directory is shared with the
  other project on the server, so nothing is downloaded twice.
- Every text embedded the same way, with no query / passage prefix: this is
  item-to-item matching, not short queries against long passages.
- One process; ONNX Runtime already uses every core, so no parallel setting.
- The embed function is passed in, so tests need neither fastembed nor a
  download.
- Vectors differ slightly between machines (ARM server, x86 laptop). Fine for
  neighbours; never compare or cache raw vectors across machines.
- No model has been compared against bge-small in either project. If it falls
  short, the next thing to try is `bge-base`.

## 4. Ingest

Every format is converted to the same thing: **an ordered list of blocks**.

| Field | Meaning |
|---|---|
| `n` | position in the document, from 1 |
| `kind` | `item`, `prose` or `heading` |
| `text` | the block's text |
| `path` | the headings above it, outermost first |
| `level`, `parent` | nesting, for sub-items |
| `detail` | a date or note attached to the item, if any |

- **Reminders PDF** — done (`src/reminders_pdf.py`); every block is an item.
- **Markdown / plain text** — done for headings and bullets (`src/markdown_list.py`, 2026-11-30: each item records the heading above it as `section`, and `propose --themes-from-sections` starts one theme per heading; `--unsorted HEADING` leaves a heading that is an unsorted pile out of the themes). Headings give `path`; bullets, numbered
  lines and checkbox lines are items; everything else is prose. A checked or
  struck-through item is marked done.
- **Google Docs** — exported to Markdown, then read by the same reader. Phase 1
  takes the exported file (the owner downloads it, or an agent session fetches
  it); the automatic pull belongs to the Drive stages.

**Scattered documents.** In a doc that mixes todo sections with notes, the
reader does not decide what is "todo-related". It keeps every block and makes a
first guess per section (mostly short list lines → likely todos). The agent
then marks each section **in** or **out**, and the owner can overrule in the
UI. Prose inside an "in" section is shown beside its items as context, and can
be promoted to an item. Nothing is deleted: an "out" section is recorded as out.

**Order and age.** A block's position is kept, and a document can declare
which end is older (§9, question 2). Where a real date exists (an item's date
line, a dated heading) it is used instead. Age is then shown everywhere: items
in a group are listed oldest first, and each group shows its oldest item and
how much of the document it spans. Age never removes anything by itself, and
for now it implies nothing else: it is only how far back in the list an item
sits (owner, 2026-10-05).

## 5. Grouping

Two levels, because distilling needs both:

- **Same thing** — near-duplicates and rewordings of one task. Tight cut. These
  collapse into one line of the new list.
- **Same theme** — items about one area. Looser cut. These become the sections
  of the new list.

Both similarity signals are computed for every item from the start; a pair
counts as close when either says so strongly or both agree moderately. An item
close to nothing stays on its own — a long personal list will have many, and
forcing them into groups would make every group worse. An item's heading path
is added to its text before comparing, so "call them" under two different
headings is not a match.

Built (`src/grouping.py`, build step 3). The two signals become one distance,
(1 − meaning) × (1 − words), where meaning is the embedding cosine measured
from the document's median pair and words is the TF-IDF cosine; it is small
when either is strong or both are moderate. One average-linkage tree (`scipy`)
is cut at two heights, 0.25 for same thing and 0.70 for same theme, so a
same-thing group always sits inside one theme. This replaces the two separate
`scikit-learn` clusterings in §3, which would not nest. Not built: adding the
heading path to the text (the Reminders list has no headings).

**On the real list, 2026-10-05:** 64 same-thing groups holding 143 of 1,355
items (54 of them pairs), and 245 themes holding 1,220 items (largest 42; 89
are pairs), with 135 items in no theme. The list has few rewordings of one
task, so most of the distilling will happen at the theme level. The cuts were
set from the counts alone. A first read of the ten largest themes and ten
groups (2026-10-05): the same-thing groups hold up; the largest themes are
mixed, because 756 of the 1,355 items hold more than one sentence and often
more than one todo. Hence `break` (§6) rather than a different cut.

The cuts start as guesses. **The review itself is the labelling:** every
confirm, merge and split is recorded (§6), so after the first document there is
a set of owner-approved groups to score the signals against and tune the cuts —
no separate labelling round.

## 6. State

In the private repo, one folder per document:

```
todo/<id>/
  original.*           as received
  items.jsonl          blocks (§4)
  work/
    proposal.json      what the algorithm suggested, and with which settings
    log.jsonl          every decision, appended, never rewritten
    distilled.md       the exported new list
```

`log.jsonl` is the only thing the agent and the UI write. One line per
decision: who (`agent` or `owner`), when, what (create / rename / merge / split
a group, move an item, keep or drop an item with a reason, set a section in or
out, set a group's distilled wording, mark a group for the owner, **confirm**).
The current state is the log replayed from the top.

Built (`src/state.py`, build step 2): the line format and the list of
operations are in that module's docstring. Three rules it settles: changing a
confirmed group in any way unconfirms it; undo is itself a line (`undo`), so
the file is never rewritten; and a line is checked against the whole log
before it is written, so a decision that makes no sense is refused, not
recorded. Added at the owner's request: `break`, owner only,
which replaces one item that holds several todos with one new item per todo
(`<n>.1`, `<n>.2`, ...); the parts' text lives in the log and each part is
then placed like any other item. The UI pre-fills the split sentence by
sentence and the owner corrects it before saving. **Themes are review state
too** (`theme`, `assign`, `fold`, and `rename` / `confirm` on a theme): a
theme is a named section holding whole groups and items that stand alone, so
a part the owner split off has somewhere to go. `propose` seeds them, one
`theme` line per proposed theme. Not built yet: `section` (no reader produces sections until the
Markdown one exists).

Why a log rather than one state file: two writers cannot overwrite each other;
undo is "ignore the last line"; the git diff reads as a history; and it records
which groups the owner actually confirmed, as opposed to ones only the agent
touched. Vectors are derived and are not committed.

## 7. Agent interface

One command with sub-commands; each prints a short, bounded JSON answer so a
session never has to read a whole document into its context.

| Command | Does |
|---|---|
| `status <id>` | counts: items, groups, confirmed, undecided, marked for the owner |
| `ingest <file>` / `propose <id>` | build the blocks / build the proposal |
| `sections <id>` | each section with its first guess, a few sample lines, in / out |
| `groups <id> [--unreviewed] [--limit N] [--offset N]` | group summaries: size, age span, sample items |
| `themes <id> [--limit N] [--offset N]` | the themes as they stand in the log, largest first: name, size, groups, age span, how many items are undecided, confirmed |
| `show <id> <group, theme or item>` | its items in age order, with their nearest outside neighbours; for one item that has several sentences, the sentence-by-sentence split |
| `break <id> <item> --who owner <text> <text> ...` | the owner's: split one item into one item per text |
| `create`, `rename`, `merge`, `split`, `move`, `keep`, `drop`, `unassign`, `draft`, `flag`, `later`, `immediate`, `theme`, `assign`, `fold`, `undo` | the edits, each one log line signed `--who` (default `agent`); new groups and themes get the next free id. `section` is not built |
| `suggest <id>` | for each group and lone item in no theme, up to three themes: those of its nearest themed items, nearest first; and `new`, the themes those members could form among themselves. Logs nothing |
| `nearest <id> <item, group or theme>` | the three themes nearest it by average distance between their items, its own left out, no cut; the theme picker lists them first. Logs nothing |
| `export <id> [--draft]` | write `distilled.md`: confirmed groups and kept items by theme, what each line replaces, what was dropped; report what is still open. `--draft` adds unconfirmed groups, marked |

Built so far (`python -m src.distill`): `status`, `propose`, `groups`,
`themes`, `show`, `suggest`, `nearest`, `break`, the edits, `export`. There is no `confirm`
command: the owner confirms in the UI. `propose` writes `proposal.json` and starts the log
with one `create` line per same-thing group and one `theme` line per theme,
signed `proposal`; it refuses to
run over an existing proposal or log.

A project skill gives the routine: check status → settle sections → go through
unreviewed groups a batch at a time → draft wording → flag anything doubtful
for the owner → stop. The agent never confirms; **only the owner confirms**.

## 8. Owner UI

For final checks, not for doing the sorting by hand.

- A queue: groups flagged by the agent first, then unconfirmed, then confirmed.
- One group per screen: its name, the drafted line, the old items in age order
  with their place in the original, and why they were put together.
- Actions: confirm; edit the name or the line; pull an item out; send an item
  to another group; split; drop with a reason; undo.
- A second view for sections of a scattered doc: in / out, with the text.
- A progress count, and a preview of the new list as it stands.
- Keyboard-first — a 1,355-item list is a few hundred groups to step through.
- Reads and writes only through the same functions as §7, on `127.0.0.1`.

Built (`python -m src.ui <id>`, then http://127.0.0.1:8377/): `src/ui.py`
serves `web/review.html` and four JSON routes; every action is one log line
signed `owner`, and the page reads the state again afterwards. The first
version is arranged by theme, not as a queue: themes down the side (largest
first, then "In no theme" and "Dropped"), and one theme per screen with its
groups and its single items. Per item: split (the box pre-filled sentence by
sentence, one new item per line), keep, drop, edit the line, theme (an existing one or a
new one named on the spot, also per group), group, nearby (the five entries written just
before and just after it in the original list, with the same one-click buttons), similar (nearest
neighbours with one-click "same group" / "same theme"), pull out. Per group
and theme: confirm, rename, edit the line, move, fold. Per item on its own and
per group: **Later** (and "Not later"), with a "Later" screen beside "Dropped", and
**Immediate** (and "Untag immediate"), with an "Immediate" screen at the top of the theme list
that shows what carries the mark at the level it was set (a marked theme as one block) and
untags it there. Per theme:
A group or lone item in no theme shows up to three **nearest themes** as one-click
buttons (`suggest`: the themes of its nearest items that have one, none when the
nearest is farther than the theme cut); this is how split parts find a home. The
"In no theme" screen also lists themes its members could form among themselves
(clusters of two or more at a looser cut, 0.75), each with **Make theme**. **Later** for the whole theme, which asks first when the theme holds undecided items,
since they will be kept, and moves the theme below the others in the theme list; **Drop theme**, which drops every item in the theme (those
inside its groups too) for one reason, as one log line that one Undo reverses. Undo. Keys: `j` / `k`
between themes, `u` undo, `/` filter. Every decision is written to the log
file at once; **Save** (`POST /api/save`) commits the log in the repository
that holds the document and pushes it, and is the only thing that does: the
button is filled while the log holds decisions the remote lacks. **Preview** (`GET /api/preview`) shows
the new list as it stands, the text `export --draft` would write (groups not yet confirmed included and
marked), and writes nothing. Not built: the flagged-first queue, why items were put together, the sections view.
Requests whose `Host` is not `127.0.0.1` / `localhost` are refused, and the
write route takes JSON only, so another site open in the browser cannot write
to the log.

**The new list** (`distilled.md`): themes as sections, one line per confirmed
group or kept item, ordered within a section by age; an appendix maps each line
to the old items it replaces, and lists what was dropped and why. A group or
kept item marked **later** (`later <id> <group, item or theme> on|off`; the owner's
word for de-prioritized) stays on the list: its line leaves its theme's section
for one "Later" section after all the themes, with the theme's name after it.
Marking an undecided item later keeps it; an item inside a group is not marked
on its own. The mark does not unconfirm anything. A kept item can be given its
own line (`draft <id> <item> <text>`, "Edit line" on the page), as a group can:
the new list shows that wording and the appendix still shows the old text.
Rewording an undecided item keeps it, and rewording a confirmed one unconfirms
it. A reworded item is matched on its new line from then on (similar, the
nearest-theme suggestions, the candidate new themes), so rewording a cryptic
entry also makes it easier to place; the line is embedded on first use, as a
split part is. Marking a theme later is one
log line: every line of the theme goes to the "Later" section and the theme's
undecided items are kept. The mark stays with the theme, so what joins it
afterwards is later too and what leaves it is not. A group, kept item or theme
marked **immediate** (`immediate <id> <group, item or theme> on|off`, owner
2026-11-22) follows the same rules, but its line stays where it is and is also
shown in an "Immediate" section at the top of the list, numbered like the line
it repeats, with the theme's name after it; a marked theme is one entry there
("All of <theme>" and its line numbers), so it is untagged as a whole. The
repeats are not new lines. A line can be both later and immediate. Re-running
the export after more review rewrites it from the log, so edits belong in the
UI, not in the exported file.

**Add** (2026-11-30): the owner types new items into the page, one per line, landing in the theme on screen or in no theme (where the nearest themes are suggested). One `add` log line per batch, so Undo takes the batch back; the items are held like split parts, with ids `0.1`, `0.2`, ... that are never reused.

## 9. For the owner to decide

1. **"Sentiment"** — **answered 2026-10-05:** it means theme / meaning. Theme
   is the only axis for now; no second label for the *kind* of item (task,
   idea, someday, thing to buy, reference) or its tone.
2. **Age** — **answered 2026-10-05:** for now age only means farther back in
   the list; it marks an item neither as important nor as stale. **Direction
   answered 2026-10-07:** the top of the first page is the oldest entry, and
   entries get newer down each page and on later pages. (Until then it was read
   the other way round.)
3. **Done items** — **answered 2026-10-05:** the owner deleted the completed
   reminders before exporting, so the list holds none; no done state or done
   section is needed.
4. **The agent reads the text.** A Claude Code session grouping your items
   means the item text passes through Claude, as it does in any session. The
   pipeline itself would call no hosted service. `docs/SCOPE.md` has been
   reworded to say this; say so if you want the agent kept away from some
   documents.
5. **The laptop** — **answered 2026-10-05:** phase 1 runs locally on the
   owner's laptop: Ubuntu 24.04, x86_64, Intel i5-4300U (4 threads), 7.5 GB
   memory, 595 GB free disk, Python 3.12 in `.venv`.
6. **Where the new list lives** — a Markdown file in the private repo is the
   phase-1 answer. Back into Reminders or a Google Doc would be a later step.

## 10. Build order

1. Embed the real list with the chosen setup, copying the other project's
   pins and call; measure time, memory and install size here and on the laptop.
2. State: the log, replay, and the accounted-for check — with tests first.
3. `propose`: two-level grouping; `status`, `groups`, `show`.
4. Edit commands and `export`; the skill. At this point an agent can distil the
   Reminders list end to end without a UI.
5. The UI.
6. The Markdown reader and section in / out, for scattered docs.
7. Score the signals against the confirmed groups; tune the cuts.
