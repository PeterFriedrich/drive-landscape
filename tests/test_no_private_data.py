"""scripts/check_no_private_data.py — the guard itself, and the repo held to it."""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("check_no_private_data", ROOT / "scripts/check_no_private_data.py")
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)

# Assembled so this file does not itself contain a link the guard would flag.
DOC_LINK = "https://docs.google." + "com/document/d/" + "x" * 30 + "/edit"
FOLDER_LINK = "https://drive.google." + "com/drive/folders/" + "y" * 30


def test_repo_tracks_no_private_data():
    assert guard.check() == []


@pytest.mark.parametrize("path", [
    "data/raw/inventory.json",
    "data/processed/items.txt",
    "output/graph.html",
    "data/raw/private/2026-01-02/manifest.json",
    "notebooks/files.jsonl.gz",
    "src/labels.csv",
    "credentials.json",
    "config/token.json",
    ".env",
])
def test_blocks_data_and_credential_paths(path):
    assert guard.check_file(path, b"x")


@pytest.mark.parametrize("path", ["data/DATA.md", "data/raw/.gitkeep", "src/inventory.py", "docs/SPEC_x.md"])
def test_allows_code_and_docs(path):
    assert guard.check_file(path, b"plain text\n") == []


@pytest.mark.parametrize("link", [DOC_LINK, FOLDER_LINK])
def test_blocks_drive_links_with_line_number(link):
    problems = guard.check_file("docs/notes.md", f"first line\nsee {link}\n".encode())
    assert len(problems) == 1 and "docs/notes.md:2:" in problems[0]


def test_blocks_large_files():
    assert guard.check_file("src/big.py", b"a" * (guard.MAX_BYTES + 1))


# --- the text check, on a made-up private repo ---

@pytest.fixture
def repo(tmp_path):
    def git(*args):
        return guard.git("-c", "user.name=t", "-c", "user.email=t@example.com", *args, root=tmp_path).decode().strip()

    private = tmp_path / guard.PRIVATE
    doc = private / "todo/todo-001"
    (doc / "work").mkdir(parents=True)
    (private / "live").mkdir()
    (private / "todo/manifest.json").write_text('[{"original_name": "Zebra Ledger.pdf"}]')
    (doc / "items.jsonl").write_text(
        '{"text": "Repaint the walrus shed. Then call the plumber about gutters", "section": "Boat Chores"}\n'
        '{"text": "buy milk", "detail": null}\n')
    (doc / "original.md").write_text("# Teapot Emergencies\n")
    (doc / "work/log.jsonl").write_text('{"op": "break", "parts": ["polish nine copper kettles"]}\n')
    (private / "live/sorted.json").write_text(
        '{"themes": [{"name": "Lantern repairs", "items": [{"text": "oil the tin lantern"}]}]}')
    with guard.gzip.open(private / "f.gz", "wt") as fh:
        fh.write('{"name": "Quarterly heron census.docx"}\n')
    (private / "inventory/2026-01-02").mkdir(parents=True)
    (private / "f.gz").rename(private / "inventory/2026-01-02/files.jsonl.gz")
    git("init", "-q")
    (tmp_path / ".gitignore").write_text("data/\n")
    git("add", ".")
    git("commit", "-qm", "base")
    return tmp_path, git


@pytest.mark.parametrize("text", [
    "see Zebra Ledger", "the boat-chores list", "## Teapot emergencies", "under Lantern Repairs",
    "repaint the\nwalrus shed", "Polish nine copper kettles!", "oil the tin lantern", "Quarterly heron census.docx",
])
def test_text_check_finds_private_text_in_a_tracked_file(repo, text):
    root, git = repo
    (root / "TODO.md").write_text(f"first line\n{text}\n")
    git("add", "TODO.md")
    problems = guard.check_text(root=root)
    assert len(problems) == 1 and problems[0].startswith("TODO.md:2:")
    assert text not in problems[0]


def test_text_check_passes_short_strings_partial_words_and_allowed_phrases(repo):
    root, git = repo
    (root / "TODO.md").write_text("buy milk; steamboat chores; Zebra Ledger\n")
    git("add", "TODO.md")
    (root / guard.PRIVATE / "guard_allow.txt").write_text("zebra ledger\n")
    assert guard.check_text(root=root) == []


def test_text_check_reads_file_paths(repo):
    root, git = repo
    (root / "zebra_ledger.py").write_text("x = 1\n")
    git("add", ".")
    assert len(guard.check_text(root=root)) == 1


def test_push_check_finds_text_a_later_commit_removed(repo):
    root, git = repo
    (root / "TODO.md").write_text("Teapot Emergencies\n")
    git("add", ".")
    git("commit", "-qm", "one")
    (root / "TODO.md").write_text("clean\n")
    git("commit", "-qam", "two")
    head = git("rev-parse", "HEAD")
    push = [f"refs/heads/x {head} refs/heads/x {'0' * 40}"]
    assert guard.check_text(root=root) == []
    assert len(guard.check_text(push, root=root)) == 1
    git("update-ref", "refs/remotes/origin/x", head)
    assert guard.check_text(push, root=root) == []
    assert guard.check_text([f"(delete) {'0' * 40} refs/heads/x {head}"], root=root) == []


def test_text_check_says_when_it_skipped(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(guard, "check_text", lambda updates=None: None)
    assert guard.main(["--text"]) == guard.EXIT_OK
    assert "SKIPPED" in capsys.readouterr().err
    monkeypatch.undo()
    assert guard.check_text(root=tmp_path) is None


def test_repo_holds_no_private_text():
    problems = guard.check_text()
    if problems is None:
        pytest.skip("text check skipped: no private repo at data/raw/private/")
    assert problems == []
