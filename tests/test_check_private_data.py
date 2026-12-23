"""Tests for scripts/check_private_data.py and the hooks that run it (T-32).

Every value here is made up. Each test commits or pushes for real, through the
repo's own hooks, in a scratch public repo with a scratch private clone, so a
hook that stops calling the check goes red too. `say()` asserts on every run that
no private value was printed.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
CONFIG = "private-data-check.json"

# Made up. The private ledger holds the amounts; leak_terms.txt the names.
LEDGER = ("# Ledger\nopening balance $48,213.77\nunits 61.25\nround 73190\n"
          "coffee 4.50 on 2026-03-04, 1200 points\n"
          "fee 5,317.00 rent 1,500.00 snack 10.00\n")
TERMS = "Fernwick Mutual  # made-up bank\nZQ\n55-0192-7\n"
SECRETS = ("48,213.77", "48213.77", "61.25", "73190", "Fernwick", "fernwick")


class Repo:
    def __init__(self, tmp):
        self.tmp, self.work, self.origin = tmp, tmp / "work", tmp / "origin.git"
        self.private = self.work / "data/raw/private"
        self.env = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
                    "HOME": str(tmp), "GIT_CONFIG_NOSYSTEM": "1"}
        # A stand-in `gh` that knows no PR, so nothing reaches the real one.
        (tmp / "bin").mkdir()
        (tmp / "bin/gh").write_text("#!/bin/sh\nexit 1\n")
        (tmp / "bin/gh").chmod(0o755)
        self.env["PATH"] = f"{tmp / 'bin'}:{self.env['PATH']}"
        self.git("init", "-q", "--bare", "-b", "master", str(self.origin), cwd=tmp)
        self.git("clone", "-q", str(self.origin), str(self.work), cwd=tmp)
        for k, v in (("user.email", "t@example.com"), ("user.name", "T"),
                     ("commit.gpgsign", "false"), ("core.hooksPath", ".githooks")):
            self.git("config", k, v)
        shutil.copytree(REPO / ".githooks", self.work / ".githooks")
        (self.work / "scripts").mkdir()
        shutil.copy(REPO / "scripts/check_private_data.py", self.work / "scripts")
        self.write(".gitignore", "data/raw/*\n__pycache__/\n")
        self.write(CONFIG, json.dumps({"private_dir": "data/raw/private",
                                       "private_repo": "someone/thing-data"}))
        self.write("data/raw/private/ledger.md", LEDGER)
        self.write("data/raw/private/leak_terms.txt", TERMS)
        self.git("add", "-A")
        self.git("commit", "-qm", "base", "--no-verify")
        self.git("push", "-q", "--no-verify", "origin", "HEAD:master")
        self.git("checkout", "-q", "-b", "feat")

    def git(self, *args, cwd=None, check=True):
        return subprocess.run(["git", *args], cwd=cwd or self.work, env=self.env,
                              capture_output=True, text=True, check=check)

    def write(self, path, text):
        p = self.work / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text) if isinstance(text, bytes) else p.write_text(text)

    @staticmethod
    def say(r):
        out = r.stdout + r.stderr
        for s in SECRETS:
            assert s not in out, "the check printed a private value"
        assert "Traceback" not in out, out
        return r.returncode, out

    def commit(self, msg="work", *flags, cwd=None):
        self.git("add", "-A", cwd=cwd)
        return self.say(self.git("commit", "-m", msg, *flags, cwd=cwd, check=False))

    def leak(self, path, text):
        """Commit past the hooks, as --no-verify would."""
        self.write(path, text)
        self.git("add", "-A")
        self.git("commit", "-qm", "work", "--no-verify")

    def push(self, *what):
        return self.say(self.git("push", "origin", *(what or ("feat",)), check=False))

    def run(self, *args, stdin=""):
        return self.say(subprocess.run(
            [sys.executable, "scripts/check_private_data.py", *args], cwd=self.work,
            env=self.env, input=stdin, capture_output=True, text=True))


@pytest.fixture
def repo(tmp_path):
    if not shutil.which("python3"):
        pytest.skip("the hooks need python3")
    return Repo(tmp_path)


LEAKS = [
    ("amount", "x = 1\nbalance = 48213.77\n", 2),
    ("amount", "about $48,213.77.\n", 1),
    ("amount", "a,48213.77,b\n", 1),
    ("amount", "7,61.25\n", 1),
    ("amount", "CAD73190 total\n", 1),
    ("amount", "id_73190\n", 1),
    ("amount", "balance = 5317\n", 1),   # private 5,317.00, as Python prints it
    ("amount", "n = 73_190\n", 1),
    ("amount", "48 213.77 and 48\u00a0213.77\n", 1),
    ("amount", "48213.77CAD\n", 1),
    ("name", "a\nb\nfernwick  mutual\n", 3),
    ("name", "FERNWICK_MUTUAL_KEY = 1\n", 1),
    ("name", "FernwickMutual\n", 1),
    ("name", "our Fernwick\nMutual's rate\n", 1),
    ("name", "with ZQ since\n", 1),
    ("name", "acct 5501927\n", 1),
    ("file", LEDGER, None),
]


@pytest.mark.parametrize("layer, text, line", LEAKS)
def test_a_leak_is_refused_at_commit_and_at_push(repo, layer, text, line):
    repo.write("notes.txt", text)
    where = f"notes.txt:{line}" if line else "notes.txt"
    for code, out in (repo.commit(), (repo.leak("notes.txt", text), repo.push())[1]):
        assert code != 0 and "BLOCKED" in out, out
        assert f"{where}: matches a private {layer}\n" in out, out


@pytest.mark.parametrize("text", [
    "points = 1200\nprice = 4.50\nwhen = 2026-03-04\n",  # private, but not distinctive
    "sha a73190b, v73190, 73190.5.1, 3.73190\n",          # inside a longer token
    "<td>zq</td> fernwick\n",                             # short term's case; half a name
    "48213.78 73191\n",
    "9,213.77 and 213.77\n",                              # the tail of 48,213.77
    "10 of 1500, 4.5\n",                                  # private, but round or short
])
def test_ordinary_text_goes_through(repo, text):
    repo.write("notes.txt", text)
    assert repo.commit()[0] == 0
    code, out = repo.push()
    assert code == 0 and "BLOCKED" not in out, out


def test_a_file_under_the_private_folder_is_refused(repo):
    repo.write("data/raw/private/new.md", "nothing distinctive\n")
    repo.git("add", "-f", "data/raw/private/new.md")
    code, out = repo.commit()
    assert code != 0 and "data/raw/private/new.md: matches a private file" in out, out


def test_a_binary_copy_of_a_private_file_is_refused(repo):
    blob = b"\0\1\2" * 40
    repo.write("data/raw/private/statement.pdf", blob)
    repo.write("copy.bin", blob)
    code, out = repo.commit()
    assert code != 0 and "copy.bin: matches a private file" in out, out


def test_binary_private_files_are_reported_as_not_compared(repo):
    repo.write("data/raw/private/statement.pdf", b"\0\1\2" * 40)
    repo.write("ok.txt", "fine\n")
    assert repo.commit()[0] == 0
    code, out = repo.push()
    assert code == 0 and "1 private file(s) aren't text" in out, out


def test_a_utf16_private_file_is_read(repo):
    repo.write("data/raw/private/export.csv", "x,90817.26\n".encode("utf-16"))
    repo.write("a.txt", "90817.26\n")
    code, out = repo.commit()
    assert code != 0 and "a.txt:1: matches a private amount" in out, out


def test_a_leak_in_a_commit_message_is_refused(repo):
    repo.write("a.txt", "fine\n")
    code, out = repo.commit("fix\n\nwas 48,213.77")
    assert code != 0 and "commit message:3: matches a private amount" in out, out
    repo.git("commit", "-qm", "fix\n\nwas 48,213.77", "--no-verify")
    code, out = repo.push()
    assert code != 0 and "message:3: matches a private amount" in out, out


def test_a_leak_in_a_path_is_refused_and_the_path_withheld(repo):
    repo.write("docs/fernwick-mutual.md", "fine\n")
    code, out = repo.commit()
    assert code != 0 and "path withheld" in out, out


def test_a_rename_to_a_private_name_is_refused_at_push(repo):
    # The file's content is already public, so no new file object is sent.
    repo.write("plain.md", "fine\n")
    assert repo.commit()[0] == 0 and repo.push()[0] == 0
    repo.git("mv", "plain.md", "fernwick-mutual.md")
    repo.git("commit", "-qm", "rename", "--no-verify")
    code, out = repo.push()
    assert code != 0 and "path withheld" in out, out


def test_a_leak_in_a_branch_name_or_a_tag_is_refused(repo):
    code, out = repo.push("feat:refs/heads/fernwick-mutual")
    assert code != 0 and "path withheld" in out, out
    repo.git("tag", "-a", "v1", "-m", "at 48213.77")
    code, out = repo.push("v1")
    assert code != 0 and "message:1: matches a private amount" in out, out


def test_a_push_source_written_with_spaces_is_checked(repo):
    repo.leak("a.txt", "48213.77\n")
    code, out = repo.push(":/work:refs/heads/feat")
    assert code != 0 and "a.txt:1: matches a private amount" in out, out
    repo.git("commit", "-q", "--allow-empty", "-m", "two words", "--no-verify")
    code, out = repo.push(":/two words:refs/heads/feat")
    assert code != 0 and "a.txt:1: matches a private amount" in out, out


def test_a_leak_removed_by_a_later_commit_still_blocks_the_push(repo):
    repo.leak("a.txt", "48213.77\n")
    repo.leak("a.txt", "gone\n")
    code, out = repo.push()
    assert code != 0 and "a.txt:1: matches a private amount" in out, out


def test_a_leak_made_in_a_merge_is_refused_at_push(repo):
    repo.leak("a.txt", "one\n")
    repo.git("checkout", "-q", "-b", "side", "origin/master")
    repo.leak("a.txt", "two\n")
    repo.git("merge", "feat", "--no-verify", check=False)
    repo.leak("a.txt", "48213.77\n")
    code, out = repo.push("side")
    assert code != 0 and "a.txt:1: matches a private amount" in out, out


def test_what_is_already_public_does_not_block_other_work(repo):
    repo.leak("old.txt", "48213.77\n")
    repo.git("push", "-q", "--no-verify", "origin", "feat")
    repo.write("new.txt", "fine\n")
    assert repo.commit()[0] == 0
    code, out = repo.push()
    assert code == 0, out


def test_allow_list_clears_only_its_own_value(repo):
    repo.write("data/raw/private/leak_allow.txt", "$73,190  # a public census count\n")
    repo.write("a.txt", "73190\n")
    assert repo.commit()[0] == 0
    repo.write("a.txt", "73190\n48213.77\n")
    code, out = repo.commit()
    assert code != 0 and "a.txt:2:" in out and "a.txt:1:" not in out, out


def test_allow_list_entry_needs_a_reason(repo):
    repo.write("data/raw/private/leak_allow.txt", "73190\n")
    repo.write("a.txt", "fine\n")
    code, out = repo.commit()
    assert code != 0 and "leak_allow.txt line 1 needs" in out, out


# What the check does when it has nothing to compare with.

def test_missing_clone_commits_with_a_notice_and_refuses_the_push(repo):
    shutil.rmtree(repo.private)
    repo.write("a.txt", "fine\n")
    code, out = repo.commit()
    assert code == 0 and "SKIPPED: private clone not found" in out, out
    code, out = repo.push()
    assert code != 0 and "Clone someone/thing-data into data/raw/private" in out, out
    assert repo.run("--history")[0] == 2


def test_missing_clone_still_lets_a_delete_through(repo):
    repo.git("push", "-q", "--no-verify", "origin", "feat:old")
    shutil.rmtree(repo.private)
    code, out = repo.push("--delete", "old")
    assert code == 0, out


@pytest.mark.parametrize("gone, says", [
    ("leak_terms.txt", "leak_terms.txt in the private clone is missing or empty"),
    ("ledger.md", "holds no files to compare with")])
def test_a_clone_with_nothing_to_compare_refuses(repo, gone, says):
    (repo.private / gone).unlink()
    repo.write("a.txt", "fine\n")
    code, out = repo.commit()
    assert code != 0 and says in out, out


def test_a_worktree_uses_the_main_clones_private_data(repo):
    wt = repo.tmp / "wt"
    repo.git("worktree", "add", "-q", "-b", "side", str(wt))
    (wt / "a.txt").write_text("48213.77\n")
    code, out = repo.commit(cwd=wt)
    assert code != 0 and "a.txt:1: matches a private amount" in out, out


def test_tracked_mode_for_ci(repo):
    assert repo.run("--tracked") == (0, "")
    repo.git("add", "-f", "data/raw/private/ledger.md")
    repo.git("commit", "-qm", "x", "--no-verify")
    shutil.rmtree(repo.private)
    code, out = repo.run("--tracked")
    assert code == 1 and "SKIPPED" in out and "matches a private file" in out, out
    repo.git("rm", "-q", "--cached", "data/raw/private/ledger.md")
    repo.git("commit", "-qm", "y", "--no-verify")
    code, out = repo.run("--tracked")
    assert code == 0 and "SKIPPED" in out, out


def test_history_mode_finds_a_leak_that_is_already_public(repo):
    assert repo.run("--history")[0] == 0
    repo.leak("a.txt", "48213.77\n")
    repo.leak("a.txt", "gone\n")
    repo.git("push", "-q", "--no-verify", "origin", "feat")
    code, out = repo.run("--history")
    assert code == 1 and "a.txt:1: matches a private amount" in out, out


# Switched on, and switched off.

def test_off_without_the_config_and_says_nothing(repo):
    repo.git("rm", "-q", CONFIG)
    repo.git("commit", "-qm", "off", "--no-verify")
    repo.git("push", "-q", "--no-verify", "origin", "feat:master")
    repo.write("a.txt", LEDGER)
    code, out = repo.commit()
    assert code == 0 and "private" not in out, out
    code, out = repo.push()
    assert code == 0 and "private" not in out, out
    assert repo.run("--tracked") == (0, "")


def test_a_branch_without_the_config_is_checked_when_the_trunk_has_it(repo):
    repo.git("rm", "-q", CONFIG)
    repo.git("commit", "-qm", "drop", "--no-verify")
    repo.write("a.txt", "48213.77\n")
    assert repo.commit()[0] != 0


@pytest.mark.parametrize("bad", ["{", "[]", "{}", '{"private_dir": "", "private_repo": "a/b"}'])
def test_a_broken_config_refuses(repo, bad):
    repo.write(CONFIG, bad)
    code, out = repo.commit()
    assert code != 0 and "needs `private_dir` and `private_repo`" in out, out


def test_a_missing_script_refuses(repo):
    (repo.work / "scripts/check_private_data.py").unlink()
    assert repo.commit()[0] != 0


def test_an_unexpected_error_refuses_without_its_message(repo):
    # Bytes that aren't UTF-8 make Python's own error message quote the file.
    repo.write("data/raw/private/leak_terms.txt", b"Fernwick Mutual \xff\n")
    repo.write("a.txt", "fine\n")
    code, out = repo.commit()
    assert code != 0 and "crashed (UnicodeDecodeError" in out, out


def test_a_verbose_commits_diff_and_comments_are_not_the_message(repo):
    (repo.tmp / "msg").write_text(
        "fix\n# on fernwick-mutual\n# ------------------------ >8 ------------------------\n"
        "-48213.77\n")
    assert repo.run("--message", str(repo.tmp / "msg")) == (0, "")


# Gaps found by /code-review on the first version.

def test_a_csv_cell_after_a_short_cell_is_read(repo):
    repo.write("data/raw/private/bank.csv", "7,219.36\n")
    repo.write("a.csv", "8,219.36\n")
    code, out = repo.commit()
    assert code != 0 and "a.csv:1: matches a private amount" in out, out


def test_a_private_amount_with_a_currency_code_attached_is_collected(repo):
    repo.write("data/raw/private/more.md", "90817.26CAD\n")
    repo.write("a.txt", "90817.26\n")
    assert repo.commit()[0] != 0


@pytest.mark.parametrize("terms", [
    b"\xef\xbb\xbfFernwick Mutual\n", b"Fernwick Mutual\t# made-up bank\n"])
def test_a_term_is_read_past_a_bom_and_a_tabbed_comment(repo, terms):
    repo.write("data/raw/private/leak_terms.txt", terms)
    repo.write("a.txt", "Fernwick Mutual\n")
    assert repo.commit()[0] != 0


@pytest.mark.parametrize("entry", ["statements/acct-73190.csv", "$48,173,190", "x 73190"])
def test_an_allow_entry_clears_no_amount_inside_it(repo, entry):
    repo.write("data/raw/private/leak_allow.txt", entry + "  # fine\n")
    repo.write("a.txt", "73190\n")
    assert repo.commit()[0] != 0


def test_a_linked_folder_in_the_clone_is_read(repo):
    (repo.tmp / "elsewhere").mkdir()
    (repo.tmp / "elsewhere/s.md").write_text("90817.26\n")
    (repo.private / "statements").symlink_to(repo.tmp / "elsewhere")
    (repo.tmp / "elsewhere/loop").symlink_to(repo.tmp / "elsewhere")
    repo.write("a.txt", "90817.26\n")
    assert repo.commit()[0] != 0


def test_history_refuses_a_shallow_clone(repo):
    repo.git("clone", "-q", "--depth", "1", f"file://{repo.origin}", str(repo.tmp / "sh"))
    shutil.copytree(repo.private, repo.tmp / "sh/data/raw/private")
    repo.work = repo.tmp / "sh"
    code, out = repo.run("--history")
    assert code == 2 and "git fetch --unshallow" in out, out


def test_history_reports_a_private_name_in_a_branch(repo):
    repo.git("branch", "fernwick-mutual")
    code, out = repo.run("--history")
    assert code == 1 and "path withheld" in out, out


def test_a_leak_already_removed_from_the_remote_is_not_pushed_back(repo):
    # origin/feat still points at the leak here: this clone hasn't fetched since.
    repo.leak("a.txt", "48213.77\n")
    repo.git("push", "-q", "--no-verify", "origin", "feat")
    subprocess.run(["git", "update-ref", "-d", "refs/heads/feat"], cwd=repo.origin,
                   env=repo.env, check=True)
    code, out = repo.push()
    assert code != 0 and "a.txt:1: matches a private amount" in out, out


# Gaps found by the two reviews after the merge (docs/FINDINGS_private_data_check.md, R1-R20).

@pytest.mark.parametrize("text", [
    "2026-03-04 48213.77\n", "2026-03-04 48,213.77\n", "219 500 48,213.77\n", "73 190 500\n",
    "[7,61.25]\n", "48,213.77CR\n", "48213.77CADtotal\n", "totalCAD48213.77\n", "48213.77EUR\n", "48213.77cad\n", "73190km\n",
    "48\u2009213.77\n", "48'213.77\n", "48213.770000000004\n", "48213.769999999997\n",
    '"Cash\\t48213.77"\n', '"total\\n48213.77"\n', '"48\\u00a0213.77"\n',
    '"print(\\"a\\\\t48213.77\\")"\n', "48&nbsp;213.77\n", "?x=%2048213.77\n"])
def test_an_amount_is_read_every_plausible_way(repo, text):
    repo.write("a.txt", text)
    code, out = repo.commit()
    assert code != 0 and "a.txt:1: matches a private amount" in out, out


@pytest.mark.parametrize("text", [
    "a3f73190bc91\n", "v73190\n", "1.2.73190\n", "0x73190ff\n", "73190abcde\n", "148213.77\n",
    "9" * 5000 + "\n"])
def test_a_number_inside_something_else_goes_through(repo, text):
    repo.write("a.txt", text)
    code, out = repo.commit()
    assert code == 0, out


@pytest.mark.parametrize("name, private, public", [
    ("s.md", "paid 2026-03-04 219.36\n", "219.36\n"),
    ("s.json", "[7,219.36]\n", "219.36\n"),
    ("s.json", "[7,219.36, 5]\n", "219.36\n"),
    ("s.json", '"Cash\\t90817.26"\n', "90817.26\n"),
    ("s.csv", '"stray quote\n7,219.36\n', "219.36\n")])
def test_a_private_amount_beside_another_number_is_collected(repo, name, private, public):
    repo.write("data/raw/private/" + name, private)
    repo.write("a.txt", public)
    assert repo.commit()[0] != 0


@pytest.mark.parametrize("cell", ['"-90,817.26"', '"CAD 90,817.26"', '"$90,817.26"', '"90,817.26"'])
def test_a_quoted_private_cell_is_one_amount(repo, cell):
    repo.write("data/raw/private/s.csv", "x," + cell + ",y\n")
    repo.write("a.txt", "817.26\n")
    code, out = repo.commit()
    assert code == 0, out
    repo.write("a.txt", "90817.26\n")
    assert repo.commit()[0] != 0


@pytest.mark.parametrize("term, text", [
    ("Qu\u00e9bec Trust", "Que\u0301bec Trust"), ("Qu\u00e9bec Trust", "Quebec Trust"),
    ("Qu\u00e9bec Trust", '"Qu\\u00e9bec Trust"'), ("O'Dell Bank", "O\u2019Dell Bank"),
    ("Fern & Wick", "Fern &amp; Wick"), ("Fernwick Mutual", "Fernwick%20Mutual"),
    ("Fernwick Mutual", "Fernwick, Mutual"), ("Fernwick Mutual", "Fernwick.Mutual"),
    ("Fernwick Mutual", "# at Fernwick\n# Mutual"), ("Fernwick Mutual", '"at\\tFernwick Mutual"'),
    ("Fernwick, Ann", "Fernwick Ann"), ("St. Albert Trust", "St Albert Trust"),
    ("St. Albert Trust", "St. Albert Trust"), ("Fernwick Inc.", "Fernwick Inc")])
def test_a_name_written_another_way_is_refused(repo, term, text):
    repo.write("data/raw/private/leak_terms.txt", term + "\n")
    repo.write("a.txt", text + "\n")
    code, out = repo.commit()
    assert code != 0 and "a.txt:1: matches a private name" in out, out


def test_a_name_is_not_joined_across_a_sentence_end(repo):
    repo.write("a.txt", "We like Fernwick. Mutual respect matters.\n")
    assert repo.commit()[0] == 0


def private_git(repo):
    for a in (("init", "-q"), ("config", "user.email", "t@example.com"),
              ("config", "user.name", "T"), ("add", "-A"), ("commit", "-qm", "a")):
        repo.git(*a, cwd=repo.private)


@pytest.mark.parametrize("attributes", ["", "*.md -diff\n"])
def test_a_private_amount_since_overwritten_is_still_private(repo, attributes):
    repo.write("data/raw/private/.gitattributes", attributes)
    private_git(repo)
    repo.write("data/raw/private/ledger.md", "balance 50111.22\n")
    repo.git("commit", "-qam", "b", cwd=repo.private)
    repo.write("a.txt", "48213.77\n")
    code, out = repo.commit()
    assert code != 0 and "a.txt:1: matches a private amount" in out, out
    repo.write("a.txt", LEDGER)  # the whole old file
    code, out = repo.commit()
    assert "a.txt: matches a private file" in out, out
    repo.write("a.txt", "fine\n")
    assert repo.commit()[0] == 0
    code, out = repo.push()
    assert code == 0 and "NOT compared" not in out, out


def test_a_worktree_reads_the_private_history_not_its_own(repo):
    # In a worktree's hook git sets GIT_DIR, which would send the log to the public repo.
    private_git(repo)
    repo.write("data/raw/private/ledger.md", "balance 50111.22\n")
    repo.git("commit", "-qam", "b", cwd=repo.private)
    wt = repo.tmp / "wt"
    repo.git("worktree", "add", "-q", "-b", "side", str(wt))
    (wt / "a.txt").write_text("48213.77\n")
    code, out = repo.commit(cwd=wt)
    assert code != 0 and "a.txt:1: matches a private amount" in out, out


def test_an_amount_the_allow_list_or_an_old_term_list_held_is_not_private_history(repo):
    repo.write("data/raw/private/leak_allow.txt", "90817.26  # public\n")
    private_git(repo)
    (repo.private / "leak_allow.txt").unlink()
    repo.git("commit", "-qam", "b", cwd=repo.private)
    repo.write("a.txt", "90817.26\n")
    assert repo.commit()[0] == 0


def test_a_private_folder_without_history_is_reported_at_push(repo):
    repo.write("a.txt", "fine\n")
    repo.commit()
    code, out = repo.push()
    assert code == 0 and "isn't a git clone" in out, out


def test_the_push_url_is_asked_what_is_public(repo):
    public = repo.tmp / "public.git"
    repo.git("clone", "-q", "--bare", str(repo.origin), str(public))
    repo.leak("a.txt", "48213.77\n")
    repo.git("push", "-q", "--no-verify", "origin", "feat")  # the fetch side only
    repo.git("remote", "set-url", "--push", "origin", str(public))
    assert repo.push()[0] != 0


def test_a_remote_that_moved_on_does_not_make_old_commits_look_new(repo):
    repo.leak("old.txt", "48213.77\n")
    repo.git("push", "-q", "--no-verify", "origin", "feat:master")
    other = repo.tmp / "other"
    repo.git("clone", "-q", str(repo.origin), str(other))
    for a in (("config", "user.email", "t@example.com"), ("config", "user.name", "T"),
              ("commit", "-q", "--allow-empty", "-m", "x"), ("push", "-q", "origin", "master")):
        repo.git(*a, cwd=other)
    repo.write("b.txt", "fine\n")
    assert repo.commit()[0] == 0
    refs = repo.git("for-each-ref").stdout
    code, out = repo.push()
    assert code == 0, out
    assert [r for r in repo.git("for-each-ref").stdout.splitlines()
            if not r.endswith("refs/remotes/origin/feat")] == [
                r for r in refs.splitlines() if not r.endswith("refs/remotes/origin/feat")]


def test_a_link_that_leads_nowhere_refuses(repo):
    (repo.private / "gone").symlink_to(repo.tmp / "nowhere")
    repo.write("a.txt", "fine\n")
    code, out = repo.commit()
    assert code != 0 and "a link in the private clone leads nowhere" in out, out


@pytest.mark.parametrize("link_first", [True, False])
def test_a_linked_folders_files_are_allowed_by_their_real_path(repo, link_first):
    prose = "ordinary prose, long enough to count as a copy\n"
    if link_first:  # some filesystems list in creation order
        (repo.private / "alink").symlink_to(repo.private / "real")
    repo.write("data/raw/private/real/f.md", prose)
    if not link_first:
        (repo.private / "alink").symlink_to(repo.private / "real")
    repo.write("data/raw/private/leak_allow.txt", "real/f.md  # published\n")
    repo.write("a.txt", prose)
    code, out = repo.commit()
    assert code == 0 and "clear nothing" not in out, out


def test_a_link_into_the_public_repo_makes_nothing_private(repo):
    repo.write("docs/p.md", "population 91234\n")
    assert repo.commit()[0] == 0
    (repo.private / "back").symlink_to(repo.work / "docs")
    repo.write("a.txt", "population 91234\n")
    assert repo.commit()[0] != 0  # not on the trunk yet, so not public yet
    repo.git("push", "-q", "--no-verify", "origin", "feat:master")
    code, out = repo.commit()
    assert code == 0, out


@pytest.mark.parametrize("entry", ["CAD 73,190", "73,190 CAD", "-73190", "($73,190)", "C$73190"])
def test_an_allow_entry_may_carry_a_sign_or_a_currency(repo, entry):
    repo.write("data/raw/private/leak_allow.txt", entry + "  # fine\n")
    repo.write("a.txt", "73190\n")
    code, out = repo.commit()
    assert code == 0 and "clear nothing" not in out, out


def test_an_allow_entry_that_clears_nothing_is_reported_by_line(repo):
    repo.write("data/raw/private/leak_allow.txt",
               "zq  # a term\nledger.md  # a file\nabout 73190  # neither\n")
    repo.write("a.txt", "fine\n")
    code, out = repo.commit()
    assert code == 0 and "line(s) 3 clear nothing" in out, out


def test_a_private_name_as_author_is_refused_at_push(repo):
    repo.write("a.txt", "fine\n")
    repo.commit("work", "-q", "--author", "Fernwick Mutual <x@example.com>")
    code, out = repo.push()
    assert code != 0 and "author: matches a private name" in out, out


def test_a_hash_line_is_checked_when_git_will_keep_it(repo):
    repo.write("a.txt", "fine\n")
    code, out = repo.commit("work\n\n#48213.77 x")
    assert code != 0 and "commit message:3: matches a private amount" in out, out


# Gaps found by /code-review on the fix.

def test_a_first_push_to_an_empty_remote_works(repo):
    empty = repo.tmp / "empty.git"
    repo.git("init", "-q", "--bare", str(empty))
    repo.git("remote", "add", "new", str(empty))
    code, out = repo.say(repo.git("push", "new", "feat", check=False))
    assert code == 0, out


def test_a_binary_file_in_the_private_history_adds_no_amounts(repo):
    repo.write("data/raw/private/s.pdf", b"%PDF \0\1\n0000081234 00000 n\n")
    private_git(repo)
    repo.write("a.txt", "81234\n")
    assert repo.commit()[0] == 0


def test_an_old_utf16_file_is_read(repo):
    repo.write("data/raw/private/s.txt", "90817.26\n".encode("utf-16"))
    private_git(repo)
    (repo.private / "s.txt").unlink()
    repo.write("a.txt", "90817.26\n")
    assert repo.commit()[0] != 0


def test_padding_zeros_do_not_make_a_number_distinctive(repo):
    repo.write("data/raw/private/s.csv", "0.00000012,1.00000001,0.00000,1.500000\n")
    repo.write("a.txt", "0.00000 0.00000034 1.000000 1.500000\n")
    code, out = repo.commit()
    assert code == 0, out


def test_a_public_file_with_private_edits_not_yet_pushed_is_private(repo):
    repo.write("docs/l.md", "placeholder\n")
    repo.commit()
    repo.git("push", "-q", "--no-verify", "origin", "feat:master")
    (repo.private / "l.md").symlink_to(repo.work / "docs/l.md")
    repo.write("docs/l.md", "balance 90817.26\n")
    assert repo.commit()[0] != 0


def test_an_allow_entry_with_float_noise_clears_it(repo):
    repo.write("data/raw/private/s.md", "51234.680000000004\n")
    repo.write("data/raw/private/leak_allow.txt", "51234.680000000004  # public\n")
    repo.write("a.txt", "51234.680000000004 and 51234.68\n")
    code, out = repo.commit()
    assert code == 0, out


def test_a_name_in_a_windows_1252_file_is_refused(repo):
    repo.write("data/raw/private/leak_terms.txt", "Qu\u00e9bec Trust\n")
    repo.write("a.csv", "Qu\u00e9bec Trust,1\n".encode("cp1252"))
    assert repo.commit()[0] != 0
    repo.write("a.csv", "Qu\u00e9bec Trust,\u20ac\n".encode("cp1252") + "Qu\u00e9bec\n".encode())
    code, out = repo.commit()
    assert code != 0 and "a.csv:1:" in out, out


def test_a_short_term_with_full_stops_keeps_its_case(repo):
    repo.write("data/raw/private/leak_terms.txt", "U.S.\n")
    repo.write("a.txt", "tell us\n")
    assert repo.commit()[0] == 0
