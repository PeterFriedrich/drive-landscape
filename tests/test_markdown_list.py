"""src/markdown_list.py on a made-up Markdown list."""
import json

from src import markdown_list

DOC = """# Shed notes

# Right Away

  - oil the gate hinge
  - 
  - fix the gate\\_latch
      - buy a latch spring

Some prose that is not a list.

# Someday:

  1. learn the accordion
  - [x] return the library books
  - ~~renew the library card~~
"""


def test_headings_become_sections_and_nothing_is_dropped_unseen():
    parsed = markdown_list.parse(DOC)
    rows = [(it["n"], it["level"], it["parent"], it["text"], it["section"], it["done"]) for it in parsed["items"]]
    assert rows == [
        (1, 0, None, "oil the gate hinge", "Right Away", False),
        (2, 0, None, "fix the gate_latch", "Right Away", False),
        (3, 1, 2, "buy a latch spring", "Right Away", False),
        (4, 0, None, "learn the accordion", "Someday", False),
        (5, 0, None, "return the library books", "Someday", True),
        (6, 0, None, "renew the library card", "Someday", True),
    ]
    summary = markdown_list.summarize(parsed)
    assert summary["empty_bullets"] == [6]
    assert summary["prose_lines"] == [10]
    assert (summary["headings"], summary["sections_with_items"], summary["items_in_no_section"]) == (3, 2, 0)


def test_main_writes_items(tmp_path):
    src = tmp_path / "notes.md"
    src.write_text(DOC, encoding="utf-8")
    assert markdown_list.main([str(src), "--out", str(tmp_path / "doc")]) == 0
    lines = (tmp_path / "doc" / "items.jsonl").read_text().splitlines()
    assert len(lines) == 6 and json.loads(lines[0])["line"] == 5
