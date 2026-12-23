"""Folder tree of one inventory snapshot, with totals rolled up into every folder.

    python -m src.tree data/raw/private/inventory/<date>

Reads files.jsonl.gz and manifest.json there; writes tree.jsonl.gz (one node per
line, parents before children) and tree_summary.json beside them. Private, like
the inventory (data/DATA.md).

A node: id, name, mime, parent, folder (bool), trashed, owned, modified, and the
rollup over everything below it: files, folders, bytes, newest, oldest (last
changes), and trashed_files. Trashed items keep their place in the tree but count
only in trashed_files. A file's own node counts itself.

Three nodes have no parent: My Drive, and two made-up ones that hold what has no
place under it, so nothing is dropped: NO_PARENT (Drive gives no folder: shared
one at a time, or orphaned) and UNSEEN_PARENT (in a folder this account cannot see).
"""
from __future__ import annotations

import argparse
import gzip
import json
import logging
from pathlib import Path

from src.inventory import FOLDER

log = logging.getLogger("tree")

NO_PARENT = "no-parent"
UNSEEN_PARENT = "unseen-parent"


def build(files: list[dict], root_id: str) -> list[dict]:
    nodes = {i: {"id": i, "name": name, "mime": FOLDER, "parent": None, "folder": True,
                 "trashed": False, "owned": i == root_id, "modified": None}
             for i, name in ((root_id, "My Drive"), (NO_PARENT, "Not in any folder"),
                             (UNSEEN_PARENT, "In a folder you can't see"))}
    for f in files:
        if f["id"] in nodes:
            raise ValueError("an id appears twice in the inventory")
        nodes[f["id"]] = {
            "id": f["id"], "name": f["name"], "mime": f["mimeType"], "parent": None,
            "folder": f["mimeType"] == FOLDER, "trashed": bool(f.get("trashed")),
            "owned": bool(f.get("ownedByMe")), "modified": f.get("modifiedTime"),
        }
    children: dict[str, list[str]] = {i: [] for i in nodes}
    for f in files:
        parents = f.get("parents") or []
        # More than one parent is a pre-2020 leftover; the first visible one is its place.
        parent = next((p for p in parents if p in nodes), UNSEEN_PARENT if parents else NO_PARENT)
        nodes[f["id"]]["parent"] = parent
        children[parent].append(f["id"])

    order = [root_id, NO_PARENT, UNSEEN_PARENT]
    for i in order:  # grows while it is walked
        order.extend(children[i])
    if len(order) != len(nodes):
        raise ValueError(f"{len(nodes) - len(order)} items sit in a parent loop, reachable from no top folder")

    size = {f["id"]: int(f.get("size", 0)) for f in files}
    for i in reversed(order):
        n = nodes[i]
        own = not n["folder"]
        live = own and not n["trashed"]
        below = [nodes[c] for c in children[i]]
        dates = [d for c in below for d in (c["newest"], c["oldest"]) if d]
        if live and n["modified"]:
            dates.append(n["modified"])
        n["files"] = live + sum(c["files"] for c in below)
        n["trashed_files"] = (own and n["trashed"]) + sum(c["trashed_files"] for c in below)
        n["folders"] = sum(c["folders"] + (c["folder"] and not c["trashed"]) for c in below)
        n["bytes"] = (size[i] if live else 0) + sum(c["bytes"] for c in below)
        n["newest"], n["oldest"] = max(dates, default=None), min(dates, default=None)
    return [nodes[i] for i in order]


def summarize(nodes: list[dict], files: list[dict]) -> dict:
    top = {n["id"]: n for n in nodes if n["parent"] is None}
    total = sum(n["files"] + n["trashed_files"] for n in top.values())
    expected = sum(f["mimeType"] != FOLDER for f in files)
    if total != expected:
        raise ValueError(f"the tree holds {total} files, the inventory {expected}")
    return {
        "files": sum(n["files"] for n in top.values()),
        "trashed_files": sum(n["trashed_files"] for n in top.values()),
        "folders": sum(n["folders"] for n in top.values()),
        "bytes": sum(n["bytes"] for n in top.values()),
        "files_not_in_any_folder": top[NO_PARENT]["files"],
        "files_in_an_unseen_folder": top[UNSEEN_PARENT]["files"],
        "with_several_parents": sum(len(f.get("parents") or []) > 1 for f in files),
        "folders_holding_no_files": sum(n["folder"] and not n["trashed"] and not n["files"]
                                        for n in nodes if n["parent"] is not None),
    }


def read_jsonl_gz(path: Path) -> list[dict]:
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("snapshot", type=Path)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

    files = read_jsonl_gz(args.snapshot / "files.jsonl.gz")
    nodes = build(files, json.loads((args.snapshot / "manifest.json").read_text())["root_id"])
    summary = summarize(nodes, files)
    with gzip.open(args.snapshot / "tree.jsonl.gz", "wt", encoding="utf-8") as fh:
        for n in nodes:
            fh.write(json.dumps(n, ensure_ascii=False) + "\n")
    (args.snapshot / "tree_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    log.info("wrote %s %s", args.snapshot / "tree.jsonl.gz", json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
