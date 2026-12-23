"""One self-contained HTML page showing a snapshot's folder tree as a zoomable treemap.

    python -m src.treemap data/raw/private/inventory/<date>

Reads tree.jsonl.gz and manifest.json (python -m src.tree writes the first) and
writes treemap.html beside them: src/treemap.html with the tree embedded. The
output holds file and folder names, so it is private (data/DATA.md).
"""
from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from src.tree import read_jsonl_gz

log = logging.getLogger("treemap")

TEMPLATE = Path(__file__).with_name("treemap.html")


def page_data(nodes: list[dict], day: str) -> dict:
    """Compact rows, parents first: [parent row or -1, id, name, folder, files, bytes, newest day, type]."""
    shown = [n for n in nodes if not n["trashed"]]
    row = {n["id"]: k for k, n in enumerate(shown)}
    rows = []
    trashed_parent = 0
    for n in shown:
        parent = n["parent"]
        if parent is not None and parent not in row:
            # A live item in a trashed folder: shown at the top level rather than lost.
            trashed_parent += 1
            parent = nodes[0]["id"]
        rows.append([-1 if parent is None else row[parent], n["id"], n["name"], int(n["folder"]),
                     n["files"], n["bytes"], (n["newest"] or "")[:10], n["mime"].rsplit(".", 1)[-1].rsplit("/", 1)[-1]])
    return {"day": day, "rows": rows, "trashed": sum(n["trashed_files"] for n in nodes if n["parent"] is None),
            "in_trashed_folder": trashed_parent}


def render(nodes: list[dict], day: str) -> str:
    # "<" is escaped so that no file name can close the script element.
    data = json.dumps(page_data(nodes, day), ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return TEMPLATE.read_text(encoding="utf-8").replace("__DATA__", data)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("snapshot", type=Path)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    day = json.loads((args.snapshot / "manifest.json").read_text())["fetched_at"][:10]
    out = args.snapshot / "treemap.html"
    out.write_text(render(read_jsonl_gz(args.snapshot / "tree.jsonl.gz"), day), encoding="utf-8")
    log.info("wrote %s (%d bytes)", out, out.stat().st_size)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
