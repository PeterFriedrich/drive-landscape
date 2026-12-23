"""Refuse a commit or push that would publish private data (DECISIONS 2026-12-21).

For a public code repo whose private data sits in a separate private repo, cloned
at a gitignored folder. Off unless the project has `private-data-check.json`:

    {"private_dir": "data/raw/private", "private_repo": "owner/name-data"}

Run by the hooks through `.githooks/private-data`:

    --staged            the staged files (pre-commit)
    --message FILE      a commit message (commit-msg)
    --push REMOTE       everything a push would send; ref lines on stdin (pre-push)
    --tracked           the files in HEAD (CI, which has no private clone)
    --history           every object on every ref; run once when switching it on

Three layers, compared with the private clone at run time:

    file     a path under private_dir, or a file identical to a private one
    name     a line of `leak_terms.txt` in the private clone (`#` starts a comment).
             Whole words, any case, with or without accents, any mix of spaces, `-`,
             `_`, `,` and line breaks between them; a term of 3 characters or fewer
             matches its exact case (TD, not <td>). Account numbers written with
             dashes belong here too. A commit's author and committer are checked.
    amount   a number in a private text file with 5+ digits, or 4+ including cents.
             Also caught without its trailing zeros (8642 for 8,642.00, 97.5 for
             97.50), unless that leaves a round number, a year or under 3 digits

"Private" includes every version in the private clone's git history: a balance that
was overwritten is still private. Where public text can be read two ways (`7,219.36`
is one amount or two cells), every reading is compared.

`leak_allow.txt` in the private clone clears a false alarm: `<value>  # <reason>`,
where the value is one amount, a term, or a private file's path in the clone. An
entry that is none of these is reported.

It prints path, line and layer, NEVER a private value, the line it is on or the
file it came from, and withholds a path that matches. Whole files are checked, not
only the changed lines. Not caught: rounded or reworded figures, a decimal comma
(51234,68), whole cents (5123468), a name joined to another word (myFernwick), and
anything inside a binary file unless the whole file is identical. The check is off on
a branch without the config if the trunk is neither `master` nor `main`.

Exit codes: 0 clean, off, or skipped (says so); 1 private data found; 2 could not
check, which refuses too. A missing clone is 2 for --push and --history, and a
printed SKIPPED for the rest: a commit is local, a push is public.

Python 3.6+, standard library only: hooks run the system `python3`.
"""

import argparse
import codecs
import csv
import hashlib
import html
import json
import os
import re
import subprocess
import sys
import unicodedata
from decimal import Decimal
from pathlib import Path
from urllib.parse import unquote

CONFIG = "private-data-check.json"
TERMS, ALLOW = "leak_terms.txt", "leak_allow.txt"
# Boilerplate two repos can share, and files too small to be evidence of a copy.
SHARED_NAMES = (".gitignore", ".gitattributes", ".gitkeep", "LICENSE", "LICENSE.md")
MIN_IDENTICAL = 32
MAX_SHOWN = 20
WITHHELD = "(path withheld: it matches too)"

DIGITS = re.compile(r"[0-9]+")
FRACTION = re.compile(r"\.[0-9]+")
# What may split thousands. A space can also separate two numbers.
SEPARATORS = ", _'\u2019\u00a0\u202f\u2009"
CURRENCY = ("CAD", "USD", "EUR", "GBP")
# A number may run into a unit or a code (51234km, 5123.46CR), not into a hash.
ENDS = re.compile(r"(?!\.[0-9])(?:$|[\W_]|[A-Za-z]{1,4}(?![^\W_])|" + "|".join(CURRENCY) + ")")
ALLOWED_AMOUNT = re.compile(
    r"[-+(]?(?:cad|usd|eur|gbp|[a-z]{0,2}\$)?\s*[-+]?"
    r"([0-9]{1,3}([" + SEPARATORS + r"])[0-9]{3}(?:\2[0-9]{3})*(?:\.[0-9]+)?|[0-9]+(?:\.[0-9]+)?)"
    r"\s*(?:cad|usd|eur|gbp|cr|dr)?\)?")
ESCAPE = re.compile(r"""\\u[0-9a-fA-F]{4}|\\x[0-9a-fA-F]{2}|\\[nrtfvb"'/\\]"""
                    r"|&#?\w{1,10};|(?:%[0-9a-fA-F]{2})+")
# Between the words of a name: not a full stop and a space, which end a sentence.
GAP = r"(?:[\s_\-,+]|\.(?!\s)|\n[ \t]*(?:#|//|\*|>|;|%))*"


class CannotCheck(Exception):
    """The check couldn't run. The message must hold no private value."""


def git(*args, **kw):
    r = subprocess.run(["git"] + list(args), stdout=subprocess.PIPE,
                       stderr=subprocess.DEVNULL, **kw)
    if r.returncode:
        raise CannotCheck("`git {}` failed".format(args[0]))
    return r.stdout


def split0(out):
    return [os.fsdecode(p) for p in out.split(b"\0") if p]


# A byte that isn't UTF-8 is read as Windows-1252, as Excel writes it.
codecs.register_error("windows", lambda e: (
    e.object[e.start:e.end].decode("cp1252", "replace"), e.end))


def decode(data):
    """Text, or None for a binary file."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    return None if b"\0" in data[:8000] else data.decode("utf-8", "windows")


def normalise(number):
    """(value, distinctive as written, distinctive with its trailing zeros gone)"""
    whole, _, frac = re.sub(r"[^\d.]", "", number).partition(".")
    whole = whole.lstrip("0")
    frac = frac[:2] + frac[2:].rstrip("0")  # 1.000000 is no more distinctive than 1.00
    written = len(whole) + len(frac) >= (4 if len(frac) == 2 else 5)
    frac = frac.rstrip("0")
    if frac:
        bare = len(whole) + len(frac) >= 3
    else:
        bare = len(whole) >= 4 and whole[-2:] != "00" and not (
            len(whole) == 4 and "1900" <= whole <= "2100")
    return whole + ("." + frac if frac else ""), written, written or bare


def starts_number(text, at):
    if not at or not text[at - 1].isalnum():
        return not (at > 1 and text[at - 1] == "." and text[at - 2].isdigit())  # a fraction
    code = text[max(at - 3, 0):at]
    return code in CURRENCY or (
        code.upper() in CURRENCY and not text[max(at - 4, 0):at - 3].isalnum())


def readings(text, private=False):
    """Yield (offset, number) for each way to read each number: a run of digits alone,
    and joined to the groups of three after it. Public text gets every reading, because
    a false alarm is cheaper than a leak. In private text `$51,234.68` is one amount;
    it is split only where a separator may stand between two numbers."""
    runs = [m.span() for m in DIGITS.finditer(text)]
    i = 0
    while i < len(runs):
        start, end = runs[i]
        i += 1
        if not starts_number(text, start):
            continue
        ends, sep, j = [], "", i - 1
        while True:
            fraction = FRACTION.match(text, runs[j][1])
            stop = fraction.end() if fraction else runs[j][1]
            ends.append(stop if ENDS.match(text, stop) else None)
            if fraction or end - start > 3 or j + 1 == len(runs):
                break
            after, (a, b) = text[runs[j][1]], runs[j + 1]
            if a != runs[j][1] + 1 or b - a != 3 or after not in SEPARATORS or (
                    sep and after != sep):
                break
            sep = after
            j += 1
        if private and sep and ends[-1] and not two_numbers(text, sep, start, ends[-1]):
            ends, i = ends[-1:], j + 1
        for stop in ends:
            if stop:
                yield start, text[start:stop]


def two_numbers(text, sep, start, stop):
    """Whether private `7,219` or `7 219` may be two numbers: a space, or a comma in a list."""
    if sep == ",":
        return text[max(start - 1, 0):start] in tuple("[,;|\t") or bool(
            re.match(r"\]|,\S", text[stop:stop + 2]))
    return sep in " _"


def forms(number):
    """`normalise` for the number as written, and without a float's noise."""
    yield normalise(number)
    whole, _, frac = re.sub(r"[^\d.]", "", number).partition(".")
    if len(frac) > 6 and len(whole) <= 15:  # 51234.680000000004, as a float prints
        yield normalise(format(round(Decimal(whole + "." + frac[:12]), 6), "f"))


def amounts(text, private=False):
    """Yield (offset, value, distinctive as written, distinctive at all)."""
    for at, number in readings(text, private):
        for form in forms(number):
            yield (at,) + form


def views(text):
    """The text, then with its JSON, HTML and URL escapes undone. Line numbers hold."""
    yield text
    for _ in range(3):  # a notebook holds escapes inside escapes
        plain = ESCAPE.sub(unescape, text)
        if plain == text:
            return
        yield plain
        text = plain


def unescape(m):
    s = m.group()
    if s[0] == "&":
        s = html.unescape(s)
    elif s[0] == "%":
        s = unquote(s)
    elif s[1] in "ux":
        s = chr(int(s[2:], 16))
    else:
        s = " " if s[1] in "nrtfvb" else s[1]
    return s.replace("\n", " ")


def private_values(text, cells):
    """The distinctive amounts in a private file. `cells`: it is a CSV, so a comma
    outside quotes separates two values."""
    found = set()
    for view in views(text):
        parts = [view]
        if cells:
            for line in view.splitlines():  # one at a time: a stray quote spoils one line
                try:
                    parts += next(csv.reader([line]), [])
                except csv.Error:
                    parts += line.split(",")
        for part in parts:
            found.update(value for _, value, written, _ in amounts(part, True) if written)
    return found


def fold(text):
    """Without accents, and with straight apostrophes."""
    text = unicodedata.normalize("NFKD", text.replace("\u2019", "'").replace("\u2018", "'"))
    return "".join(c for c in text if not unicodedata.combining(c))


def term_regex(term):
    parts = re.split(r"([\s_\-,.]+)", fold(term).strip(" _-,.\t"))
    pattern = re.escape(parts[0])
    for between, word in zip(parts[1::2], parts[2::2]):
        # `St. Albert` holds the full stop and space that GAP refuses.
        pattern += (r"[\s_\-,.]*" if "." in between else GAP) + re.escape(word)
    flags = "" if len(re.sub(r"[.,]", "", term)) <= 3 else "(?i)"
    return re.compile(flags + r"(?<![^\W_])" + pattern + r"(?![^\W_])")


def is_csv(name):
    return name.lower().endswith(".csv")


def blob_sha(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def inside(path, folder):
    return path == folder or path.startswith(folder + os.sep)


class Private:
    """What the private clone holds. Nothing here is ever printed or saved."""

    def __init__(self, root, public=None):
        """`public`: {real path: blob} of files that are already public. A link in the
        private clone that leads to one, unchanged, doesn't make it private."""
        allowed = {}
        for n, line in enumerate(self._lines(root / ALLOW), 1):
            if not line.strip() or line.startswith("#"):
                continue
            value, reason = (re.split(r"\s+#", line, 1) + [""])[:2]
            if not value.strip() or not reason.strip():
                raise CannotCheck("{} line {} needs `<value>  # <reason>`".format(ALLOW, n))
            allowed[value.strip().lower()] = n
        # Only an entry that is one number clears an amount, not one that holds one.
        ok_amounts = {v: ALLOWED_AMOUNT.fullmatch(v) for v in allowed}
        ok_amounts = {v: {f[0] for f in forms(m.group(1))} for v, m in ok_amounts.items() if m}

        terms = [re.split(r"\s+#", l, 1)[0].strip() for l in self._lines(root / TERMS)
                 if not l.startswith("#")]
        terms = [t for t in terms if t]
        if not terms:
            raise CannotCheck("{} in the private clone is missing or empty".format(TERMS))
        if any(not re.search(r"[^\W_]", fold(t)) for t in terms):
            raise CannotCheck("{} has a line with no letter or digit".format(TERMS))
        self.terms = [term_regex(t) for t in terms if t.lower() not in allowed]

        self.blobs, self.amounts, self.unread = set(), set(), 0
        self.paths = set()  # lower case, to tell a real allow entry from a typo
        files, seen, real_root = 0, set(), os.path.realpath(str(root))
        for base, dirs, names in os.walk(str(root), onerror=self._unreadable,
                                       followlinks=True):
            if os.path.realpath(base) in seen:  # a link back into a folder already read
                dirs[:] = []
                continue
            seen.add(os.path.realpath(base))
            dirs[:] = [d for d in dirs if d != ".git"]
            for name in names:
                p = Path(base) / name
                if name == ".git":
                    continue
                if not p.exists():
                    raise CannotCheck("a link in the private clone leads nowhere, so what "
                                      "it points at can't be compared")
                real = os.path.realpath(str(p))
                if not p.is_file():
                    continue
                # A linked folder's files go by their real path, whichever is read first.
                rel = Path(real).relative_to(real_root).as_posix() if inside(
                    real, real_root) else p.relative_to(root).as_posix()
                if rel in (TERMS, ALLOW) or name in SHARED_NAMES:
                    continue
                data = p.read_bytes()
                if public and public.get(real) == blob_sha(data):
                    continue
                files += 1
                self.paths.add(rel.lower())
                if len(data) >= MIN_IDENTICAL and rel.lower() not in allowed:
                    self.blobs.add(blob_sha(data))
                text = decode(data)
                if text is None:
                    self.unread += 1
                else:
                    self.amounts |= private_values(text, is_csv(name))
        if not files:
            raise CannotCheck("the private clone holds no files to compare with")
        self.no_history = self._history(root, allowed)
        self.amounts.difference_update(*ok_amounts.values())
        known = set(ok_amounts) | {t.lower() for t in terms} | self.paths
        self.unused = sorted(n for v, n in allowed.items() if v not in known)

    def _history(self, root, allowed):
        """Add every version the private repo has held. Returns why it couldn't, if so."""
        if not (root / ".git").exists():
            return "the private folder isn't a git clone"
        # In a hook, git's own variables point at the public repo.
        at = {"cwd": str(root),
              "env": {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}}
        paths = {}
        for line in git("rev-list", "--objects", "--all", **at).splitlines():
            sha, _, path = line.partition(b" ")
            paths[sha.decode()] = os.fsdecode(path)
        seen = set()  # versions of a file share most lines
        for sha, kind, data in objects(paths, **at):
            path = paths[sha]
            if kind != "blob" or path in (TERMS, ALLOW) or path.split("/")[-1] in SHARED_NAMES:
                continue
            self.paths.add(path.lower())
            if len(data) >= MIN_IDENTICAL and path.lower() not in allowed:
                self.blobs.add(sha)
            cells = is_csv(path)
            for line in (decode(data) or "").splitlines():
                if (cells, line) not in seen:
                    seen.add((cells, line))
                    self.amounts |= private_values(line, cells)
        if git("rev-parse", "--is-shallow-repository", **at).strip() == b"true":
            return "the private clone holds only recent commits"
        return None

    @staticmethod
    def _unreadable(err):
        raise CannotCheck("a folder in the private clone can't be read")

    @staticmethod
    def _lines(path):
        return path.read_text(encoding="utf-8-sig").splitlines() if path.is_file() else []

    def find(self, text):
        """Yield (line, layer) for each match in `text`."""
        for view in views(text):
            for line in self.names(view):
                yield line, "name"
            for at, value, _, distinctive in amounts(view):
                if distinctive and value in self.amounts:
                    yield view.count("\n", 0, at) + 1, "amount"

    def names(self, text):
        folded = fold(text)
        for rx in self.terms:
            for m in rx.finditer(folded):
                yield folded.count("\n", 0, m.start()) + 1


class Check:
    def __init__(self, private_dir, private):
        self.dir, self.private, self.found = private_dir, private, set()

    def path(self, path):
        """Check a path; returns how it may be shown."""
        shown = path
        if self.private:
            layers = {layer for _, layer in self.private.find(path)}
            if layers:
                shown = WITHHELD
            self.found.update((shown, 0, layer) for layer in layers)
        if path == self.dir or path.startswith(self.dir + "/"):
            self.found.add((shown, 0, "file"))
        return shown

    def data(self, path, data, sha=None):
        shown = self.path(path)
        if not self.private:
            return
        if (sha or blob_sha(data)) in self.private.blobs:
            self.found.add((shown, 0, "file"))
        text = decode(data)
        if text is not None:
            self.text(shown, text)

    def text(self, where, text):
        if self.private:
            self.found.update((where, line, layer) for line, layer in self.private.find(text))

    def people(self, where, header):
        """The names on a commit or tag. Not its amounts: a date is a long number."""
        for line in header.split("\n"):
            role = line.partition(" ")[0]
            if self.private and role in ("author", "committer", "tagger"):
                self.found.update(("{} {}".format(where, role), 0, "name")
                                  for _ in self.private.names(line))


def objects(shas, **at):
    """Yield (sha, type, data) for each object, one at a time."""
    p = subprocess.Popen(["git", "cat-file", "--batch"], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, **at)
    try:
        for sha in shas:
            p.stdin.write(sha.encode() + b"\n")
            p.stdin.flush()
            head = p.stdout.readline().split()
            if len(head) != 3:
                raise CannotCheck("git couldn't read an object")
            data = p.stdout.read(int(head[2]))
            p.stdout.read(1)
            yield sha, head[1].decode(), data
    finally:
        p.stdin.close()
        p.stdout.close()
        p.wait()


def check_tree(check, raw):
    """`raw` is `git diff --cached --raw -z` output: every added or changed file."""
    fields = split0(raw)
    paths = {}
    for meta, path in zip(fields[::2], fields[1::2]):
        mode, sha = meta.split()[1], meta.split()[3]
        if mode == "160000":  # a submodule: a pointer, no content
            check.path(path)
        elif mode != "000000":
            paths.setdefault(sha, []).append(path)
    for sha, _, data in objects(paths):
        for path in paths[sha]:
            check.data(path, data, sha)


def check_commits(check, revs):
    """Every commit message, tag, path and file that `revs` adds."""
    # Names first: a rename adds no new file object, so only this sees it.
    for path in sorted(set(split0(git("log", "-c", "--root", "--no-renames", "--format=",
                                      "--name-only", "-z", *revs)))):
        check.path(path.lstrip("\n"))
    paths = {}
    for line in git("rev-list", "--objects", *revs).split(b"\n"):
        if line:
            sha, _, path = line.partition(b" ")
            paths[sha.decode()] = os.fsdecode(path)
    for sha, kind, data in objects(paths):
        if kind == "blob":
            check.data(paths[sha], data, sha)
        elif kind != "tree":
            head, _, message = data.decode("utf-8", "windows").partition("\n\n")
            check.text("{} {} message".format(kind, sha[:10]), message)
            check.people("{} {}".format(kind, sha[:10]), head)


def ref_line(line):
    """git's four fields. The first is copied as typed and may hold spaces."""
    fields = line.rsplit(" ", 3)
    if len(fields) != 4:
        raise CannotCheck("unexpected input from git push")
    return fields


def check_push(check, remote, lines):
    revs = []
    for line in lines:
        _, sha, ref, _ = ref_line(line)
        if not sha.strip("0"):
            continue  # a delete publishes nothing
        check.path(ref)
        revs.append(sha)
    if revs:
        check_commits(check, revs + ["--not"] + on_remote(remote))


def on_remote(remote):
    """The commits the remote has now, of those this clone holds. Asked, not read from
    `refs/remotes/`: a stale one would pass a leak since removed from the remote. If
    the remote doesn't answer, nothing counts as public and everything is checked.
    Branch tips this clone lacks are fetched, without touching any ref: otherwise a
    remote that has moved on would make its older commits look unpublished."""
    try:
        listed = [l.split(b"\t") for l in git("ls-remote", remote, timeout=30).splitlines()]
    except (CannotCheck, subprocess.TimeoutExpired):
        return []
    if not listed:
        return []

    def held():
        known = git("cat-file", "--batch-check",
                    input=b"\n".join(sorted({sha for sha, _ in listed})) + b"\n")
        return {f[0]: f[1] for f in (l.split() for l in known.splitlines())}

    have = held()
    lacking = sorted({sha.decode() for sha, ref in listed
                      if ref.startswith(b"refs/heads/") and have.get(sha) == b"missing"})
    if lacking:
        try:
            git("fetch", "--quiet", "--no-tags", "--no-write-fetch-head", remote, *lacking,
                timeout=120)
            have = held()
        except (CannotCheck, subprocess.TimeoutExpired):
            pass  # more is checked than needs to be
    return [sha.decode() for sha, kind in have.items() if kind == b"commit"]


def strip_message(text):
    """The message git will keep: no comment lines, no `commit -v` diff. Without an
    editor (`commit -m`) git keeps both, and tells its hooks so with GIT_EDITOR=:"""
    if os.environ.get("GIT_EDITOR") == ":":
        return text
    text = re.split(r"(?m)^# -+ >8 -+$", text)[0]
    return "\n".join("" if l.startswith("#") else l for l in text.split("\n"))


def load_config(root):
    """The project's settings, or None when the check is off. Read from the trunk
    too, so a branch older than the switch-on doesn't turn it off."""
    text = None
    if (root / CONFIG).is_file():
        text = (root / CONFIG).read_text(encoding="utf-8")
    else:
        for trunk in ("origin/master", "origin/main"):
            r = subprocess.run(["git", "show", trunk + ":" + CONFIG],
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            if r.returncode == 0:
                text = r.stdout.decode("utf-8")
                break
    if text is None:
        return None
    try:
        cfg = json.loads(text)
        private_dir = cfg["private_dir"].strip("/")
        cfg["private_repo"] + ""
    except (ValueError, KeyError, TypeError, AttributeError):
        private_dir = ""
    if not private_dir:
        raise CannotCheck("{} needs `private_dir` and `private_repo`".format(CONFIG))
    return private_dir, cfg["private_repo"]


def find_clone(roots, private_dir):
    """The private clone here, or in the main clone when this is a worktree."""
    for base in roots:
        if (base / private_dir).is_dir():
            return base / private_dir
    return None


def on_trunk(roots):
    """{real path: blob} of the files on the remote's trunk: public already."""
    for trunk in ("origin/master", "origin/main"):
        try:
            files = split0(git("ls-tree", "-r", "-z", "--full-tree", trunk))
        except CannotCheck:
            continue
        found = {}
        for meta, _, path in (f.partition("\t") for f in files):
            for r in roots:
                found[os.path.join(os.path.realpath(str(r)), path)] = meta.split()[2]
        return found
    return {}


def report(check):
    found = sorted(check.found)
    print("\nBLOCKED: this would publish private data.\n", file=sys.stderr)
    for where, line, layer in found[:MAX_SHOWN]:
        print("  {}{}: matches a private {}".format(
            where, ":{}".format(line) if line else "", layer), file=sys.stderr)
    if len(found) > MAX_SHOWN:
        print("  and {} more".format(len(found) - MAX_SHOWN), file=sys.stderr)
    print("""
  The value isn't shown on purpose; open the line to see it. Remove it. If it is
  already in a commit, amend or rebase that commit: a later one that deletes it
  still publishes it.

  A false alarm? Ask the owner. If they agree, add the value to {} in the
  private clone as `<value>  # <reason>`. Don't use --no-verify.
""".format(ALLOW), file=sys.stderr)


def main(argv=None):
    ap = argparse.ArgumentParser()
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--staged", action="store_true")
    mode.add_argument("--message", metavar="FILE")
    mode.add_argument("--push", metavar="REMOTE")
    mode.add_argument("--tracked", action="store_true")
    mode.add_argument("--history", action="store_true")
    args = ap.parse_args(argv)

    root = Path(os.fsdecode(git("rev-parse", "--show-toplevel").rstrip(b"\n")))
    cfg = load_config(root)
    if cfg is None:
        return 0
    private_dir, private_repo = cfg
    common = Path(os.fsdecode(git("rev-parse", "--git-common-dir").rstrip(b"\n")))
    roots = (root, (Path.cwd() / common).resolve().parent)
    clone = find_clone(roots, private_dir)
    lines = [l for l in sys.stdin.read().splitlines() if l.strip()] if args.push else []
    publishes = args.history or any(ref_line(l)[1].strip("0") for l in lines)
    if clone is None:
        if publishes:
            raise CannotCheck("the private clone is missing, so names and amounts can't "
                              "be compared. Clone {} into {}".format(private_repo, private_dir))
        if not args.push:
            print("private-data check SKIPPED: private clone not found; names and amounts "
                  "were NOT checked", file=sys.stderr)
    private = Private(clone, on_trunk(roots)) if clone else None
    check = Check(private_dir, private)

    if args.staged:
        check_tree(check, git("diff", "--cached", "--raw", "-z", "--no-renames",
                              "--no-abbrev", "--diff-filter=d"))
    elif args.message:
        check.text("commit message", strip_message(
            Path(args.message).read_text(encoding="utf-8", errors="replace")))
    elif args.push:
        check_push(check, args.push, lines)
    elif args.tracked:
        for sha_path in split0(git("ls-tree", "-r", "-z", "HEAD")):
            meta, _, path = sha_path.partition("\t")
            check.path(path)
            if private and meta.split()[1] == "blob":
                check.data(path, git("cat-file", "blob", meta.split()[2]), meta.split()[2])
    else:
        if git("rev-parse", "--is-shallow-repository").strip() == b"true":
            raise CannotCheck("this clone holds only recent commits. Run `git fetch --unshallow`")
        for ref in git("for-each-ref", "--format=%(refname)").splitlines():
            check.path(os.fsdecode(ref))
        check_commits(check, ["--all"])

    if private and private.unused:
        print("private-data check: {} line(s) {} clear nothing. Each must be one amount, a "
              "line of {} or a private file's path".format(
                  ALLOW, ", ".join(map(str, private.unused)), TERMS), file=sys.stderr)
    if publishes and private and private.no_history:
        print("private-data check: {}, so amounts since changed there were NOT "
              "compared".format(private.no_history), file=sys.stderr)
    if publishes and private and private.unread:
        print("private-data check: {} private file(s) aren't text, so amounts inside them "
              "were NOT compared".format(private.unread), file=sys.stderr)
    if check.found:
        report(check)
        return 1
    return 0


if __name__ == "__main__":
    # An unexpected error refuses too, and names only its type: a message or a
    # traceback could hold the private text being read.
    try:
        code = main()
    except CannotCheck as e:
        print("\nBLOCKED: the private-data check couldn't run: {}.\n".format(e), file=sys.stderr)
        code = 2
    except Exception as e:
        tb = e.__traceback__
        while tb.tb_next:
            tb = tb.tb_next
        print("\nBLOCKED: the private-data check crashed ({} at line {} of {}).\n".format(
            type(e).__name__, tb.tb_lineno, os.path.basename(tb.tb_frame.f_code.co_filename)),
            file=sys.stderr)
        code = 2
    sys.exit(code)
