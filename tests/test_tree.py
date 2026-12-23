"""src/tree.py and src/treemap.py on a made-up Drive."""
import gzip
import json

import pytest

from src import tree, treemap
from src.inventory import FOLDER

DOC = "application/vnd.google-apps.document"


def item(id, parent=None, mime=DOC, **kw):
    return {"id": id, "name": f"name {id}", "mimeType": mime, "ownedByMe": True,
            "modifiedTime": "2025-01-01T00:00:00.000Z", **({"parents": [parent]} if parent else {}), **kw}


FILES = [
    item("deep", "sub", size="70", modifiedTime="2020-05-05T00:00:00.000Z"),  # listed before its folder
    item("a", "root", FOLDER),
    item("sub", "a", FOLDER),
    item("empty", "root", FOLDER),
    item("one", "a", size="30", modifiedTime="2026-02-02T00:00:00.000Z"),
    item("binned", "a", size="999", trashed=True, modifiedTime="2026-12-12T00:00:00.000Z"),
    item("loose", ownedByMe=False),
    item("theirs", "not-visible", ownedByMe=False),
    item("two-homes", parents=["not-visible", "sub"]),
]


@pytest.fixture
def nodes():
    return {n["id"]: n for n in tree.build(FILES, "root")}


def test_every_item_is_in_the_tree_once_after_its_parent(nodes):
    order = list(nodes)
    assert sorted(order) == sorted([f["id"] for f in FILES] + ["root", tree.NO_PARENT, tree.UNSEEN_PARENT])
    assert all(order.index(n["parent"]) < order.index(i) for i, n in nodes.items() if n["parent"])


def test_folders_roll_up_everything_below_them(nodes):
    a = nodes["a"]
    assert (a["files"], a["folders"], a["bytes"], a["trashed_files"]) == (3, 1, 100, 1)
    assert a["oldest"].startswith("2020-05-05") and a["newest"].startswith("2026-02-02")
    assert nodes["root"]["files"] == 3 and nodes["root"]["folders"] == 3
    assert nodes["empty"]["files"] == 0 and nodes["empty"]["newest"] is None


def test_items_with_no_visible_place_are_kept_apart(nodes):
    assert nodes["loose"]["parent"] == tree.NO_PARENT
    assert nodes["theirs"]["parent"] == tree.UNSEEN_PARENT
    assert nodes["two-homes"]["parent"] == "sub"


def test_summary_accounts_for_every_file(nodes):
    s = tree.summarize(list(nodes.values()), FILES)
    assert s["files"] + s["trashed_files"] == sum(f["mimeType"] != FOLDER for f in FILES)
    assert (s["files_not_in_any_folder"], s["files_in_an_unseen_folder"], s["with_several_parents"]) == (1, 1, 1)
    assert s["folders_holding_no_files"] == 1
    with pytest.raises(ValueError):
        tree.summarize(list(nodes.values()), FILES + [item("lost")])


def test_a_parent_loop_or_a_repeated_id_stops_the_build():
    with pytest.raises(ValueError, match="loop"):
        tree.build([item("x", "y", FOLDER), item("y", "x", FOLDER)], "root")
    with pytest.raises(ValueError, match="twice"):
        tree.build([item("x", "root"), item("x", "root")], "root")


def test_page_rows_leave_out_trash_and_say_how_much(nodes):
    data = treemap.page_data(list(nodes.values()), "2026-12-23")
    rows = {r[1]: r for r in data["rows"]}
    assert "binned" not in rows and data["trashed"] == 1 and data["in_trashed_folder"] == 0
    assert data["rows"][rows["deep"][0]][1] == "sub"
    assert rows["a"][4:7] == [3, 100, "2026-02-02"]


def test_a_live_item_in_a_trashed_folder_is_still_on_the_page():
    nodes = tree.build([item("bin", "root", FOLDER, trashed=True), item("kept", "bin")], "root")
    data = treemap.page_data(nodes, "2026-12-23")
    assert data["in_trashed_folder"] == 1 and [r[0] for r in data["rows"] if r[1] == "kept"] == [0]


def test_a_file_name_cannot_break_out_of_the_page():
    html = treemap.render(tree.build([item("x", "root", name="</script><b>hi")], "root"), "2026-12-23")
    assert "</script><b>" not in html and "__DATA__" not in html


def test_both_commands_run_on_a_snapshot_folder(tmp_path):
    with gzip.open(tmp_path / "files.jsonl.gz", "wt", encoding="utf-8") as fh:
        fh.writelines(json.dumps(f) + "\n" for f in FILES)
    (tmp_path / "manifest.json").write_text('{"root_id": "root", "fetched_at": "2026-12-23T10:00:00+00:00"}')
    assert tree.main([str(tmp_path)]) == 0 and treemap.main([str(tmp_path)]) == 0
    assert json.loads((tmp_path / "tree_summary.json").read_text())["files"] == 5
    assert "name two-homes" in (tmp_path / "treemap.html").read_text(encoding="utf-8")
