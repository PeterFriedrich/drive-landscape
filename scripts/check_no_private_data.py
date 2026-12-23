"""Keep Drive data out of this repo. This repo is code; data lives in the private repo.

Checks every tracked file (or, with ``--staged``, every file in the index):

  1. nothing under ``data/`` or ``output/`` except the allow-list below;
  2. no data-shaped or credential files anywhere (by name);
  3. no file over ``MAX_BYTES``;
  4. no Google Drive / Docs link in any text file — a link carries a file id.

A second check, for text, needs the private repo cloned at ``data/raw/private/``
and says so when it is skipped (CI never has the clone). It fails on a file, or a
file path, holding a list name, heading, theme or group name of ``NAME_WORDS`` or
more words, or an item, note or Drive file name of ``TEXT_WORDS`` or more, compared
word by word, ignoring case, punctuation and line breaks. Known-harmless phrases go
one per line in the private repo's ``guard_allow.txt``, never here. A hit prints the
place and where in the private repo the text is, never the text.
It cannot see shorter strings, rewordings, part of a sentence, Drive ids, commit
messages, branch names or PR text; those still rest on the author.

The first check is run by ``.githooks/pre-commit`` (``--staged``), the text check by
``.githooks/pre-push`` (``--push``: every file version in the commits being pushed),
and both by ``tests/test_no_private_data.py``. Exit codes: 0 ok; 7 a violation.

Usage:
    python scripts/check_no_private_data.py            # tracked files
    python scripts/check_no_private_data.py --staged   # the index
    python scripts/check_no_private_data.py --text     # tracked files, text check
"""
from __future__ import annotations

import argparse
import gzip
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXIT_OK = 0
EXIT_FAIL = 7

DATA_DIRS = ("data/", "output/")
ALLOWED_IN_DATA = {"data/DATA.md", "data/raw/.gitkeep", "data/processed/.gitkeep", "output/.gitkeep"}
DATA_SUFFIXES = (
    ".jsonl", ".gz", ".zip", ".csv", ".tsv", ".parquet", ".npy", ".npz", ".pkl",
    ".sqlite", ".db", ".xlsx", ".docx", ".pdf", ".geojson",
)
CREDENTIAL_NAMES = {"credentials.json", "token.json", "client_secret.json"}
MAX_BYTES = 500_000
DRIVE_LINK = re.compile(
    r"(?:docs\.google\.com/(?:document|spreadsheets|presentation|forms|drawings)/d/"
    r"|drive\.google\.com/(?:file/d/|drive/(?:u/\d+/)?folders/|open\?id=|uc\?))[\w-]{10,}"
)

PRIVATE = Path("data/raw/private")
NAME_WORDS = 2
TEXT_WORDS = 3
WORD = re.compile(r"[^\W_]+")
SENTENCE_END = re.compile(r"[.!?;]\s+|\n")


def git(*args: str, root: Path = ROOT) -> bytes:
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True).stdout


def paths(staged: bool, root: Path = ROOT) -> list[str]:
    cmd = ["diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"] if staged else ["ls-files", "-z"]
    return [p for p in git(*cmd, root=root).decode().split("\0") if p]


def content(path: str, staged: bool, root: Path = ROOT) -> bytes:
    return git("show", f":{path}", root=root) if staged else (root / path).read_bytes()


def check_file(path: str, blob: bytes) -> list[str]:
    out = []
    name = path.rsplit("/", 1)[-1]
    if path.startswith(DATA_DIRS) and path not in ALLOWED_IN_DATA:
        out.append(f"{path}: under a data directory — data belongs in the private repo (data/raw/private/)")
    if name.lower().endswith(DATA_SUFFIXES):
        out.append(f"{path}: data-shaped file ({name.rsplit('.', 1)[-1]})")
    if name in CREDENTIAL_NAMES or name == ".env" or name.startswith(".env."):
        out.append(f"{path}: credential file")
    if len(blob) > MAX_BYTES:
        out.append(f"{path}: {len(blob):,} bytes, over the {MAX_BYTES:,} limit")
    if b"\0" not in blob[:8192]:
        for n, line in enumerate(blob.decode("utf-8", errors="replace").splitlines(), 1):
            if DRIVE_LINK.search(line):
                out.append(f"{path}:{n}: Google Drive/Docs link (carries a file id)")
    return out


def check(staged: bool = False, root: Path = ROOT) -> list[str]:
    problems = []
    for p in paths(staged, root):
        if not staged and not (root / p).is_file():
            continue  # deleted in the working tree, or a submodule
        problems += check_file(p, content(p, staged, root))
    return problems


def words(text: str) -> tuple[str, ...]:
    return tuple(w.casefold() for w in WORD.findall(text.replace("'", "").replace("\u2019", "")))


def json_lines(path: Path) -> list[dict]:
    with (gzip.open if path.suffix == ".gz" else open)(path, "rt", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def private_strings(private: Path):
    """(minimum words, text, source file) for everything the text check looks for."""
    def names(path, values):
        return [(NAME_WORDS, v, path) for v in values if v]

    def texts(path, values):
        return [(TEXT_WORDS, part, path) for v in values if v for part in (v, *SENTENCE_END.split(v))]

    manifest = private / "todo/manifest.json"
    if manifest.is_file():
        yield from names(manifest, [Path(d["original_name"]).stem for d in json.loads(manifest.read_text())])
    for path in private.glob("todo/*/items.jsonl"):
        rows = json_lines(path)
        yield from names(path, [r.get("section") for r in rows])
        yield from texts(path, [r.get(k) for r in rows for k in ("text", "detail")])
    for path in private.glob("todo/*/work/log.jsonl"):
        rows = json_lines(path)
        yield from names(path, [r.get("name") for r in rows])
        yield from texts(path, [r.get(k) for r in rows for k in ("text", "note", "reason")])
        yield from texts(path, [t for r in rows for k in ("parts", "texts") for t in r.get(k, ())])
    for path in [*private.glob("todo/*/original.md"), *private.glob("live/snapshots/*.md")]:
        lines = path.read_text(encoding="utf-8").splitlines()
        yield from names(path, [x for x in lines if x.startswith("#")])
        yield from texts(path, [x for x in lines if not x.startswith("#")])
    path = private / "live/sorted.json"
    if path.is_file():
        themes = json.loads(path.read_text(encoding="utf-8"))["themes"]
        yield from names(path, [t["name"] for t in themes])
        yield from texts(path, [i.get(k) for t in themes for i in t["items"] for k in ("text", "from")])
    for path in private.glob("inventory/*/files.jsonl.gz"):
        yield from texts(path, [r.get("name") for r in json_lines(path)])


def private_index(private: Path) -> dict[tuple[str, ...], dict[tuple[str, ...], str]]:
    """Phrases to look for, keyed by their first two words; the value names the source file."""
    allow = private / "guard_allow.txt"
    allowed = {words(x) for x in allow.read_text(encoding="utf-8").splitlines()} if allow.is_file() else set()
    index: dict = {}
    for least, text, path in private_strings(private):
        phrase = words(text)
        if len(phrase) >= least and phrase not in allowed:
            index.setdefault(phrase[:2], {}).setdefault(phrase, path.relative_to(private).as_posix())
    return index


def find_text(path: str, blob: bytes, index: dict) -> list[str]:
    out = [f"{path}: the file's path holds text from the private repo's {src}" for _, src in matches([path], index)]
    if b"\0" not in blob[:8192]:
        lines = blob.decode("utf-8", errors="replace").splitlines()
        out += [f"{path}:{n}: text from the private repo's {src}" for n, src in matches(lines, index)]
    return out


def matches(lines: list[str], index: dict) -> list[tuple[int, str]]:
    flat = [(w, n) for n, line in enumerate(lines, 1) for w in words(line)]
    tokens = tuple(w for w, _ in flat)
    return sorted({
        (flat[i][1], src)
        for i in range(len(tokens) - 1)
        for phrase, src in index.get(tokens[i:i + 2], {}).items()
        if tokens[i:i + len(phrase)] == phrase
    })


def pushed_files(updates: list[str], root: Path = ROOT) -> dict[tuple[str, str], str]:
    """{(path, blob): commit} for every file version in commits no remote has yet.

    `updates` are git's pre-push lines: local ref, local sha, remote ref, remote sha.
    """
    found: dict = {}
    for update in updates:
        sha = update.split()[1]
        if not sha.strip("0"):
            continue  # a branch delete
        for commit in git("rev-list", sha, "--not", "--remotes", root=root).decode().split():
            raw = git("diff-tree", "--root", "-m", "-r", "-z", "--no-renames", "--no-commit-id",
                      "--diff-filter=AMT", commit, root=root).decode()
            fields = [f for f in raw.split("\0") if f]
            for meta, path in zip(fields[::2], fields[1::2]):
                if meta.split()[1] != "160000":  # a submodule has no blob
                    found.setdefault((path, meta.split()[3]), commit)
    return found


def check_text(updates: list[str] | None = None, root: Path = ROOT, private: Path | None = None) -> list[str] | None:
    """Problems in the tracked files, or in the pushed commits; None when the private repo is not here."""
    private = private or root / PRIVATE
    if not (private / "todo/manifest.json").is_file():
        return None
    index = private_index(private)
    if updates is None:
        return [p for f in paths(False, root) if (root / f).is_file()
                for p in find_text(f, (root / f).read_bytes(), index)]
    return [f"{commit[:9]} {p}" for (path, blob), commit in pushed_files(updates, root).items()
            for p in find_text(path, git("cat-file", "blob", blob, root=root), index)]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--staged", action="store_true", help="check the index instead of tracked files")
    ap.add_argument("--text", action="store_true", help="look for the private repo's text in tracked files")
    ap.add_argument("--push", action="store_true", help="the same in the commits being pushed (pre-push lines on stdin)")
    args = ap.parse_args(argv)
    if args.text or args.push:
        found = check_text(sys.stdin.read().splitlines() if args.push else None)
        if found is None:
            print(f"PRIVATE-DATA GUARD: text check SKIPPED, no private repo at {PRIVATE}/", file=sys.stderr)
        problems = found or []
    else:
        problems = check(args.staged)
    for p in problems:
        print(f"PRIVATE-DATA GUARD: {p}", file=sys.stderr)
    if problems:
        print("Blocked. This repo is public code; see data/DATA.md \"Where the data lives\".", file=sys.stderr)
        return EXIT_FAIL
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
