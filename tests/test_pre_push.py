"""Tests for .githooks/pre-push: it blocks a push to a branch whose PR merged.

Before these, deleting the hook or making it exit 0 on its first line passed
the suite (TODO T-19 step 1, F17 in docs/FINDINGS_session_safety_net.md). Each
test pushes for real, to a bare scratch origin, with the repo's own hook and a
stand-in `gh` that reports the PR state the test sets.

PATH holds only a scratch bin of symlinks, so the real `gh` (installed here and
on the CI runner) can never answer for the stand-in.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parents[1] / ".githooks"
TOOLS = ("git", "bash", "sh", "env", "cat", "tr")


def _git(cwd, *args, env=None, check=False):
    return subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True,
                          text=True, check=check)


@pytest.fixture
def push(tmp_path):
    """Returns push(pr_state, *refspecs, gh=True) -> CompletedProcess of `git
    push` (default refspec `feat`), from a clone on branch `feat` with one commit
    not on origin/master. The stand-in `gh` knows a PR for `feat` and `master`."""
    origin, work, bin_ = tmp_path / "origin.git", tmp_path / "work", tmp_path / "bin"
    bin_.mkdir()
    for t in TOOLS:
        real = shutil.which(t)
        if real is None:
            pytest.skip(f"no {t} on PATH")
        (bin_ / t).symlink_to(real)
    subprocess.run(["git", "init", "-q", "--bare", "-b", "master", str(origin)],
                   check=True)
    subprocess.run(["git", "clone", "-q", str(origin), str(work)], check=True,
                   capture_output=True)
    for k, v in (("user.email", "t@example.com"), ("user.name", "T"),
                 ("core.hooksPath", str(HOOKS))):
        _git(work, "config", k, v, check=True)
    (work / "a.txt").write_text("a")
    _git(work, "add", "-A", check=True)
    _git(work, "commit", "-qm", "base", "--no-gpg-sign", check=True)
    _git(work, "push", "-q", "--no-verify", "origin", "HEAD:master", check=True)
    _git(work, "checkout", "-q", "-b", "feat", check=True)
    (work / "b.txt").write_text("b")
    _git(work, "add", "-A", check=True)
    _git(work, "commit", "-qm", "feat work", "--no-gpg-sign", check=True)

    def run(state, *what, gh=True):
        fake = bin_ / "gh"
        if fake.exists():
            fake.unlink()
        if gh:
            # `feat` and `master` have a PR, as with the real `gh pr view <branch>`. It
            # drains stdin: the hook must not let `gh` eat the other ref lines.
            fake.write_text(f'#!/bin/sh\ncat >/dev/null\ncase "$3" in feat|master) echo {state};; *) exit 1;; esac\n')
            fake.chmod(0o755)
        env = {"PATH": str(bin_), "HOME": str(tmp_path),
               "GIT_CONFIG_NOSYSTEM": "1"}
        return _git(work, "push", "-q", "origin", *(what or ("feat",)), env=env)
    run.work = work
    return run


def test_push_to_a_merged_prs_branch_is_blocked(push):
    r = push("MERGED")
    assert r.returncode != 0, r.stderr
    assert "BLOCKED" in r.stderr and "1 commit(s)" in r.stderr


def test_push_to_an_open_prs_branch_goes_through(push):
    r = push("OPEN")
    assert r.returncode == 0, r.stderr
    assert "BLOCKED" not in r.stderr


def test_a_merged_branch_with_nothing_new_goes_through(push):
    # Everything on feat is already on the trunk: re-pushing it strands nothing.
    assert _git(push.work, "push", "-q", "--no-verify", "origin",
                "feat:master").returncode == 0
    r = push("MERGED")
    assert r.returncode == 0, r.stderr


def test_no_gh_fails_open(push):
    r = push("MERGED", gh=False)
    assert r.returncode == 0, r.stderr


# The hook judges the refs being pushed, not the branch that is checked out
# (T-12 step 3; F10 in docs/FINDINGS_session_safety_net.md).

def test_a_merged_branch_is_blocked_while_another_is_checked_out(push):
    _git(push.work, "checkout", "-q", "master", check=True)
    r = push("MERGED", "feat")
    assert r.returncode != 0 and "BLOCKED: 'feat'" in r.stderr, r.stderr


def test_a_merged_branch_is_blocked_from_a_detached_head(push):
    _git(push.work, "checkout", "-q", "--detach", check=True)
    r = push("MERGED", "HEAD:refs/heads/feat")
    assert r.returncode != 0 and "BLOCKED: 'feat'" in r.stderr, r.stderr


def test_a_local_branch_pushed_to_a_merged_branchs_name_is_blocked(push):
    _git(push.work, "checkout", "-q", "-b", "feat-local", check=True)
    r = push("MERGED", "feat-local:feat")
    assert r.returncode != 0 and "BLOCKED: 'feat'" in r.stderr, r.stderr


def test_a_merged_branch_is_blocked_when_pushed_after_another_ref(push):
    _git(push.work, "branch", "aaa", check=True)
    r = push("MERGED", "aaa", "feat")
    assert r.returncode != 0 and "BLOCKED: 'feat'" in r.stderr, r.stderr


@pytest.mark.parametrize("what", [
    ("--delete", "other"), ("v1",), ("feat:master",), ("--delete", "feat")])
def test_other_refs_go_through_while_on_a_merged_branch(push, what):
    _git(push.work, "tag", "v1", check=True)
    _git(push.work, "push", "-q", "--no-verify", "origin",
         "HEAD:refs/heads/other", "HEAD:refs/heads/feat", check=True)
    _git(push.work, "commit", "-q", "--allow-empty", "-m", "more",
         "--no-gpg-sign", check=True)
    r = push("MERGED", *what)
    assert r.returncode == 0, r.stderr


def test_a_source_written_with_spaces_is_still_judged(push):
    # git copies the source as typed into the line, so fields count from the right.
    r = push("MERGED", ":/feat work:refs/heads/feat")
    assert r.returncode != 0 and "BLOCKED: 'feat'" in r.stderr, r.stderr


def test_a_merged_branch_goes_through_when_the_same_push_lands_it_on_the_trunk(push):
    r = push("MERGED", "feat:master", "feat")
    assert r.returncode == 0, r.stderr


def test_a_block_says_the_other_refs_were_held_back(push):
    _git(push.work, "branch", "aaa", check=True)
    r = push("MERGED", "aaa", "feat")
    assert r.returncode != 0 and "Nothing was pushed" in r.stderr, r.stderr
    assert "Nothing was pushed" not in push("MERGED", "feat").stderr
