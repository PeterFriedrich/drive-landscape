"""Turn a Markdown list (a Google Doc exported or read as Markdown) into one row per item.

    python -m src.markdown_list NOTES.md --out data/raw/private/todo/todo-002

Writes <out>/items.jsonl and <out>/extract_summary.json. Both are private — see
data/DATA.md.

A heading opens a section, and each item records the heading it sits under
(`section`), so that `python -m src.distill propose --themes-from-sections` can
start the review with one theme per heading. Bullets, numbered lines and
checkbox lines are items; indentation gives `level` and `parent`. A checked
or struck-through item is marked `done`. Every other non-blank line is prose:
it is not an item, but the summary counts it and gives its line numbers, and
the same goes for empty bullets, so nothing is dropped unseen.
"""
from __future__ import annotations

import argparse
import json
import logging
import re
from pathlib import Path

log = logging.getLogger("markdown_list")

HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
BULLET = re.compile(r"^(\s*)(?:[-*+]|\d+[.)])\s+(?:\[([ xX])\]\s+)?(.*)$")
STRUCK = re.compile(r"^~~(.*)~~$")
ESCAPE = re.compile(r"\\([\\`*_{}\[\]()#+\-.!~])")


def _clean(text: str) -> str:
    return ESCAPE.sub(r"\1", text.replace(" ", " ")).strip()


def parse(text: str) -> dict:
    items, prose, empty, headings = [], [], [], []
    section = None
    stack: list[tuple[int, int]] = []  # (indent, n) of the open items above
    for no, raw in enumerate(text.splitlines(), 1):
        if not raw.strip():
            continue
        if m := HEADING.match(raw):
            section = _clean(m.group(2)).rstrip(":").strip() or None
            headings.append({"line": no, "level": len(m.group(1)), "text": section})
            stack = []
            continue
        if not (m := BULLET.match(raw)):
            prose.append(no)
            continue
        indent, box, body = len(m.group(1).expandtabs(4)), m.group(2), _clean(m.group(3))
        struck = STRUCK.match(body)
        if struck:
            body = struck.group(1).strip()
        if not body:
            empty.append(no)
            continue
        while stack and stack[-1][0] >= indent:
            stack.pop()
        n = len(items) + 1
        items.append({
            "n": n, "level": len(stack), "parent": stack[-1][1] if stack else None,
            "text": body, "detail": None, "section": section, "line": no,
            "done": bool(struck) or (box is not None and box in "xX"),
        })
        stack.append((indent, n))
    return {"items": items, "prose_lines": prose, "empty_bullets": empty, "headings": headings}


def summarize(parsed: dict) -> dict:
    items = parsed["items"]
    sections: dict = {}
    for it in items:
        sections[it["section"]] = sections.get(it["section"], 0) + 1
    return {
        "items": len(items), "top_level": sum(it["level"] == 0 for it in items),
        "done": sum(it["done"] for it in items),
        "headings": len(parsed["headings"]),
        "sections_with_items": len(sections), "items_in_no_section": sections.get(None, 0),
        "prose_lines": parsed["prose_lines"], "empty_bullets": parsed["empty_bullets"],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("markdown", type=Path)
    ap.add_argument("--out", type=Path, required=True, help="directory for items.jsonl")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

    parsed = parse(args.markdown.read_text(encoding="utf-8"))
    summary = summarize(parsed)
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "items.jsonl").open("w", encoding="utf-8") as fh:
        for it in parsed["items"]:
            fh.write(json.dumps(it, ensure_ascii=False) + "\n")
    (args.out / "extract_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    log.info("wrote %s %s", args.out, json.dumps(summary))
    if summary["prose_lines"]:
        log.warning("%d prose line(s) are not items: lines %s", len(summary["prose_lines"]), summary["prose_lines"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
