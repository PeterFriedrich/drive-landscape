"""src/distill.py end to end on a made-up document with hand-made vectors."""
import json
import os

import numpy as np
import pytest

from src import distill, state

TEXTS = [
    "oil the gate hinge",           # 1  same thing as 2
    "oil the gate hinge today",     # 2
    "fix the gate latch",           # 3  same theme as 1-2
    "renew the library card",       # 4  same theme as 5
    "return the library books",     # 5
    "learn the accordion",          # 6  close to nothing
]
VECTORS = np.array([
    [1, 0, 0, 0], [1, 0, 0, 0], [0.6, 0.8, 0, 0],
    [0, 0, 1, 0], [0, 0, 0.6, 0.8],
    [0, -0.6, 0, -0.8],
])


@pytest.fixture
def root(tmp_path):
    doc = tmp_path / "doc-1"
    (doc / "work").mkdir(parents=True)
    (doc / "items.jsonl").write_text(
        "".join(json.dumps({"n": n, "text": t, "detail": None}) + "\n" for n, t in enumerate(TEXTS, 1)))
    np.save(doc / "work" / "vectors.npy", VECTORS)
    return tmp_path


def run(root, capsys, *argv):
    code = distill.main(["--root", str(root), *argv])
    return code, json.loads(capsys.readouterr().out)


def test_propose_writes_both_levels_and_starts_the_log(root, capsys):
    code, out = run(root, capsys, "propose", "doc-1")
    assert code == 0
    assert out == {
        "items": 6, "groups": 1, "items_in_groups": 2, "largest_group": 2,
        "themes": 2, "items_in_themes": 5, "largest_theme": 3, "items_in_no_theme": 1,
    }
    proposal = json.loads((root / "doc-1" / "work" / "proposal.json").read_text())
    assert [g["items"] for g in proposal["groups"]] == [[1, 2]]
    assert [t["items"] for t in proposal["themes"]] == [[1, 2, 3], [4, 5]]
    assert proposal["settings"]["same_cut"] == 0.25
    log = state.read_log(root / "doc-1" / "work" / "log.jsonl")
    assert [(e["who"], e["op"], e.get("groups"), e["items"]) for e in log] == [
        ("proposal", "create", None, [1, 2]),
        ("proposal", "theme", ["g1"], [3]),
        ("proposal", "theme", [], [4, 5]),
    ]
    assert log[0]["name"] in TEXTS[:2] and log[1]["name"] in TEXTS[:3]

    code, out = run(root, capsys, "status", "doc-1")
    assert (out["in_groups"], out["undecided"], out["proposed"]) == (2, 4, True)
    assert (out["themes"], out["in_no_theme"]) == (2, 1)


def test_propose_refuses_to_replace_a_proposal(root, capsys):
    run(root, capsys, "propose", "doc-1")
    code, out = run(root, capsys, "propose", "doc-1")
    assert code == 1 and "Move it away first" in out["error"]


def test_propose_needs_vectors_for_every_item(root, capsys):
    np.save(root / "doc-1" / "work" / "vectors.npy", VECTORS[:5])
    code, out = run(root, capsys, "propose", "doc-1")
    assert code == 1 and "5 vectors for 6 items" in out["error"]
    assert not (root / "doc-1" / "work" / "proposal.json").exists()


def test_groups_lists_oldest_first_and_can_leave_out_reviewed_ones(root, capsys):
    run(root, capsys, "propose", "doc-1")
    _, out = run(root, capsys, "groups", "doc-1")
    assert (out["total"], out["shown"]) == (1, 1)
    g = out["groups"][0]
    assert (g["group"], g["size"], g["oldest"], g["span"], g["confirmed"]) == ("g1", 2, 1, [1, 2], False)
    assert g["sample"] == [TEXTS[0], TEXTS[1]]

    state.append(root / "doc-1", {"who": "agent", "op": "draft", "group": "g1", "text": "Oil the gate hinge"})
    assert run(root, capsys, "groups", "doc-1", "--unreviewed")[1]["total"] == 0
    assert run(root, capsys, "groups", "doc-1")[1]["groups"][0]["draft"] == "Oil the gate hinge"


def test_themes_are_paged_largest_first(root, capsys):
    run(root, capsys, "propose", "doc-1")
    _, out = run(root, capsys, "themes", "doc-1", "--limit", "1")
    assert (out["total"], out["shown"]) == (2, 1)
    name = out["themes"][0].pop("name")
    assert name in TEXTS[:3]
    assert out["themes"][0] == {
        "theme": "t1", "size": 3, "groups": 1, "oldest": 1, "span": [1, 3], "undecided": 1,
        "confirmed": False, "sample": [TEXTS[0], TEXTS[1], TEXTS[2]],
    }
    _, out = run(root, capsys, "themes", "doc-1", "--limit", "1", "--offset", "1")
    assert out["themes"][0]["theme"] == "t2"


def test_show_gives_the_items_and_their_nearest_outside_neighbours(root, capsys):
    run(root, capsys, "propose", "doc-1")
    _, out = run(root, capsys, "show", "doc-1", "g1")
    assert [it["n"] for it in out["items"]] == [1, 2]
    assert out["nearest_outside"][0]["n"] == 3
    assert out["nearest_outside"][0]["where"] == "undecided"
    assert all(it["n"] not in (1, 2) for it in out["nearest_outside"])

    _, out = run(root, capsys, "show", "doc-1", "t1")
    assert [(it["n"], it["where"]) for it in out["items"]] == [(1, "g1"), (2, "g1"), (3, "undecided")]
    assert out["groups"] == ["g1"] and {it["theme"] for it in out["items"]} == {"t1"}
    assert {it["n"]: it["theme"] for it in out["nearest_outside"]}[6] is None

    state.append(root / "doc-1", {"who": "agent", "op": "assign", "item": 6, "theme": "t1"})
    _, out = run(root, capsys, "show", "doc-1", "t1")
    assert [it["n"] for it in out["items"]] == [1, 2, 3, 6]

    code, out = run(root, capsys, "show", "doc-1", "g99")
    assert code == 1 and "no group, theme or item 'g99'" in out["error"]


def test_suggest_points_what_is_in_no_theme_at_the_themes_of_its_nearest_items(root, capsys):
    run(root, capsys, "propose", "doc-1")
    assert run(root, capsys, "suggest", "doc-1")[1] == {"items": {}, "groups": {}, "new": []}  # 6 is close to nothing
    run(root, capsys, "assign", "doc-1", "3", "none")
    before = len(state.read_log(root / "doc-1" / "work" / "log.jsonl"))
    assert run(root, capsys, "suggest", "doc-1")[1] == {"items": {"3": ["t1"]}, "groups": {}, "new": []}
    run(root, capsys, "assign", "doc-1", "3", "t1")
    run(root, capsys, "assign", "doc-1", "g1", "none")
    assert run(root, capsys, "suggest", "doc-1")[1] == {"items": {}, "groups": {"g1": ["t1"]}, "new": []}
    run(root, capsys, "assign", "doc-1", "4", "none")
    run(root, capsys, "assign", "doc-1", "5", "none")  # t2 is gone; 4 and 5 could be a theme again, 6 joins nothing
    new = run(root, capsys, "suggest", "doc-1")[1]["new"]
    assert len(new) == 1 and (new[0]["items"], new[0]["groups"]) == ([4, 5], []) and new[0]["named_after"] in (4, 5)
    assert len(state.read_log(root / "doc-1" / "work" / "log.jsonl")) == before + 4  # suggest logs nothing


def test_nearest_ranks_the_other_themes_for_an_item_a_group_or_a_theme(root, capsys):
    run(root, capsys, "propose", "doc-1")  # t1: g1 (1, 2) and 3; t2: 4 and 5; 6 in no theme
    names = lambda member: [t["theme"] for t in run(root, capsys, "nearest", "doc-1", member)[1]["themes"]]
    assert names("t2") == ["t1"] and names("g1") == ["t2"] and names("3") == ["t2"]  # its own theme left out
    six = run(root, capsys, "nearest", "doc-1", "6")[1]["themes"]
    assert len(six) == 2 and six[0]["distance"] <= six[1]["distance"]  # no cut: even far themes are ranked
    code, out = run(root, capsys, "nearest", "doc-1", "g99")
    assert code == 1 and "no group, theme or item 'g99'" in out["error"]


def test_long_text_is_cut(root, capsys):
    doc = root / "doc-1"
    rows = [json.loads(line) for line in (doc / "items.jsonl").read_text().splitlines()]
    rows[0]["text"] = "oil the gate hinge " * 20
    (doc / "items.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    run(root, capsys, "propose", "doc-1")
    _, out = run(root, capsys, "show", "doc-1", "g1")
    assert max(len(it["text"]) for it in out["items"]) == distill.TEXT_CHARS


def test_show_on_an_item_suggests_a_split_only_when_it_has_several_sentences(root, capsys):
    doc = root / "doc-1"
    rows = [json.loads(line) for line in (doc / "items.jsonl").read_text().splitlines()]
    rows[5]["text"] = "Learn the accordion. Oil the gate hinge? Renew the library card"
    (doc / "items.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    _, out = run(root, capsys, "show", "doc-1", "6")
    assert out["item"] == 6
    assert out["split"] == ["Learn the accordion.", "Oil the gate hinge?", "Renew the library card"]
    assert [it["n"] for it in out["items"]] == [6]
    assert 6 not in [it["n"] for it in out["nearest_outside"]]
    assert "split" not in run(root, capsys, "show", "doc-1", "1")[1]


def test_distances_are_worked_out_once_until_the_parts_or_the_vectors_change(root, capsys, embedded, monkeypatch):
    run(root, capsys, "propose", "doc-1")
    built = []
    real = distill.grouping.combined_distance
    monkeypatch.setattr(distill.grouping, "combined_distance", lambda v, texts: built.append(len(texts)) or real(v, texts))
    monkeypatch.setattr(distill, "_distance_cache", (None, None))
    first = run(root, capsys, "show", "doc-1", "3")[1]
    assert run(root, capsys, "show", "doc-1", "3")[1] == first and run(root, capsys, "show", "doc-1", "g1")[0] == 0
    assert built == [6]
    run(root, capsys, "keep", "doc-1", "3")  # a decision that changes no text
    assert run(root, capsys, "show", "doc-1", "3")[0] == 0 and built == [6]
    run(root, capsys, "break", "doc-1", "6", "--who", "owner", "oil the gate hinge again", "renew the library card too")
    assert run(root, capsys, "show", "doc-1", "6.1")[1]["nearest_outside"][0]["n"] in (1, 2)
    assert built == [6, 8]
    vectors = root / "doc-1" / "work" / "vectors.npy"
    os.utime(vectors, ns=(1, vectors.stat().st_mtime_ns + 1))
    run(root, capsys, "show", "doc-1", "3")
    assert built == [6, 8, 8]


def test_a_reworded_item_is_matched_on_its_new_line(root, capsys, embedded):
    run(root, capsys, "propose", "doc-1")
    assert run(root, capsys, "show", "doc-1", "6")[1]["nearest_outside"][0]["distance"] > 0.9  # close to nothing
    assert run(root, capsys, "suggest", "doc-1")[1]["items"] == {}
    run(root, capsys, "draft", "doc-1", "6", "oil the gate hinge again")
    nearest = run(root, capsys, "show", "doc-1", "6")[1]["nearest_outside"][0]
    assert nearest["n"] in (1, 2) and nearest["distance"] < 0.5
    assert run(root, capsys, "suggest", "doc-1")[1]["items"] == {"6": ["t1"]}
    run(root, capsys, "unassign", "doc-1", "6")  # the line goes with the keep, and so does the match
    assert run(root, capsys, "show", "doc-1", "6")[1]["nearest_outside"][0]["distance"] > 0.9


@pytest.fixture
def embedded(root, monkeypatch):
    """Parts embed with a made-up function: the gate direction, or the library one."""
    calls = []

    def fake(model):
        assert model == "made-up-model"

        def embed(texts):
            calls.append(list(texts))
            return np.array([[1, 0, 0, 0] if "gate" in t else [0, 0, 1, 0] for t in texts], dtype=float)
        return embed

    (root / "doc-1" / "work" / "embed_summary.json").write_text(json.dumps({"model": "made-up-model"}))
    monkeypatch.setattr(distill, "fastembed_fn", fake)
    return calls


def test_break_makes_parts_that_show_among_their_neighbours(root, capsys, embedded):
    run(root, capsys, "propose", "doc-1")
    code, out = run(root, capsys, "break", "doc-1", "6", "--who", "owner", "oil the gate hinge again", "renew the library card too")
    assert code == 0
    assert out == {"item": 6, "parts": [
        {"n": "6.1", "text": "oil the gate hinge again"}, {"n": "6.2", "text": "renew the library card too"}]}
    _, out = run(root, capsys, "status", "doc-1")
    assert (out["broken"], out["parts"], out["undecided"]) == (1, 2, 5)

    _, out = run(root, capsys, "show", "doc-1", "6.1")
    assert out["item"] == "6.1" and out["items"][0]["where"] == "undecided"
    assert (out["nearest_outside"][0]["n"], out["nearest_outside"][0]["where"]) in ((1, "g1"), (2, "g1"))
    _, out = run(root, capsys, "show", "doc-1", "g1")
    assert out["nearest_outside"][0]["n"] == "6.1"
    assert 6 not in [it["n"] for it in out["nearest_outside"]]
    _, out = run(root, capsys, "show", "doc-1", "6")
    assert out["parts"] == ["6.1", "6.2"] and out["items"][0]["where"] == "broken"
    assert embedded == [["oil the gate hinge again", "renew the library card too"]]  # embedded once, then cached

    state.append(root / "doc-1", {"who": "agent", "op": "move", "item": "6.1", "group": "g1"})
    g = run(root, capsys, "groups", "doc-1")[1]["groups"][0]
    assert (g["size"], g["oldest"], g["span"]) == (3, 1, [1, "6.1"])
    assert g["sample"][-1] == "oil the gate hinge again"


def test_break_is_refused_from_anyone_but_the_owner(root, capsys):
    code, out = run(root, capsys, "break", "doc-1", "6", "--who", "agent", "a", "b")
    assert code == 1 and "only the owner breaks" in out["error"]
    assert not (root / "doc-1" / "work" / "log.jsonl").read_text()


def test_parts_cannot_be_embedded_without_knowing_the_model(root, capsys):
    run(root, capsys, "break", "doc-1", "6", "--who", "owner", "a", "b")
    code, out = run(root, capsys, "show", "doc-1", "1")
    assert code == 1 and "model the items were embedded with is unknown" in out["error"]


def test_edits_append_one_line_each_and_number_new_groups_and_themes(root, capsys):
    run(root, capsys, "propose", "doc-1")  # g1 = 1, 2; t1 = g1 + 3; t2 = 4, 5
    doc = root / "doc-1"
    steps = [
        (("create", "doc-1", "library", "4", "5"), {"group": "g2", "items": [4, 5]}),
        (("theme", "doc-1", "paper", "g2", "6"), {"theme": "t3", "groups": ["g2"], "items": [6]}),
        (("split", "doc-1", "g2", "books", "5"), {"new": "g3", "items": [5]}),
        (("rename", "doc-1", "g3", "library books"), {"group": "g3"}),
        (("rename", "doc-1", "t3", "desk"), {"theme": "t3"}),
        (("merge", "doc-1", "g2", "g3"), {"into": "g2", "groups": ["g3"]}),
        (("move", "doc-1", "3", "g1"), {"item": 3}),
        (("draft", "doc-1", "g1", "Fix the gate"), {"text": "Fix the gate"}),
        (("flag", "doc-1", "g1", "latch too?"), {"note": "latch too?"}),
        (("keep", "doc-1", "6"), {"item": 6}),
        (("assign", "doc-1", "6", "none"), {"item": 6, "theme": None}),
        (("assign", "doc-1", "g2", "t1"), {"group": "g2", "theme": "t1"}),
        (("drop", "doc-1", "6", "not this year"), {"reason": "not this year"}),
        (("undo", "doc-1"), {}),
        (("unassign", "doc-1", "6"), {"item": 6}),
        (("create", "doc-1", "again", "6"), {"group": "g4"}),  # g3 was merged away; its id is not reused
    ]
    for argv, fields in steps:
        code, out = run(root, capsys, *argv)
        assert code == 0, out
        assert out["logged"]["who"] == "agent" and out["logged"]["op"] == argv[0]
        assert fields.items() <= out["logged"].items()
    st, _ = state.load(doc)
    assert {gid: g["items"] for gid, g in st["groups"].items()} == {"g1": [1, 2, 3], "g2": [4, 5], "g4": [6]}
    assert st["themes"] == {"t1": {"name": st["themes"]["t1"]["name"], "groups": ["g1", "g2"], "items": [], "later": False, "immediate": False, "confirmed": False}}
    assert len(state.read_log(doc / "work" / "log.jsonl")) == 3 + len(steps)

    code, out = run(root, capsys, "fold", "doc-1", "t1", "t9")
    assert code == 1 and "no theme 't9'" in out["error"]
    code, out = run(root, capsys, "keep", "doc-1", "g1")
    assert code == 1 and "not an item: 'g1'" in out["error"]
    assert len(state.read_log(doc / "work" / "log.jsonl")) == 3 + len(steps)


def test_immediate_repeats_a_line_at_the_top_and_untags(root, capsys):
    run(root, capsys, "propose", "doc-1")
    doc = root / "doc-1"
    run(root, capsys, "draft", "doc-1", "g1", "Oil the gate hinge")
    run(root, capsys, "keep", "doc-1", "3")
    assert run(root, capsys, "immediate", "doc-1", "g1", "maybe")[0] == 1
    run(root, capsys, "immediate", "doc-1", "g1", "on")
    run(root, capsys, "immediate", "doc-1", "4", "on")  # undecided, so it is kept too
    code, out = run(root, capsys, "export", "doc-1", "--draft")
    assert out["immediate"] == 2 and 4 in state.load(doc)[0]["kept"]
    lines = (doc / "work" / "distilled.md").read_text().splitlines()
    top = lines.index("## Immediate")
    assert top == 2 and top < min(i for i, l in enumerate(lines) if l.startswith("## ") and i > top)
    shown = [l for l in lines[top + 2 :] if l.startswith("- ")][:2]
    for line in shown:  # each repeat names the number of the line it repeats, which is still in place
        k = line.rsplit("[", 1)[1]
        assert sum(l.endswith(f"[{k}") and l.startswith("- ") for l in lines) == 2
    assert out["lines"] == 3  # the repeats are not new lines

    t1 = next(iter(state.load(doc)[0]["themes"]))
    run(root, capsys, "immediate", "doc-1", t1, "on")
    run(root, capsys, "export", "doc-1", "--draft")
    lines = (doc / "work" / "distilled.md").read_text().splitlines()
    whole = [l for l in lines if l.startswith("- All of ")]
    assert len(whole) == 1 and lines.index("## Immediate") < lines.index(whole[0])

    for member in ("g1", "4", t1):
        run(root, capsys, "immediate", "doc-1", member, "off")
    code, out = run(root, capsys, "export", "doc-1", "--draft")
    assert out["immediate"] == 0 and "## Immediate" not in (doc / "work" / "distilled.md").read_text()


def test_export_writes_confirmed_groups_and_kept_items_by_theme(root, capsys):
    run(root, capsys, "propose", "doc-1")
    doc = root / "doc-1"
    run(root, capsys, "draft", "doc-1", "g1", "Oil the gate hinge")
    run(root, capsys, "keep", "doc-1", "3")
    run(root, capsys, "keep", "doc-1", "5")
    run(root, capsys, "drop", "doc-1", "6", "not this year")
    code, out = run(root, capsys, "export", "doc-1")
    assert code == 0
    assert {k: v for k, v in out.items() if k != "wrote"} == {
        "lines": 2, "sections": 2, "later": 0, "immediate": 0, "dropped": 1, "undecided": 1, "groups_not_confirmed": 1}
    md = (doc / "work" / "distilled.md").read_text()
    assert "Oil the gate hinge" not in md and "- fix the gate latch [1]" in md
    assert "- 6: learn the accordion — not this year" in md
    assert "1 groups not confirmed (left out" in md

    state.append(doc, {"who": "owner", "op": "confirm", "group": "g1"})
    run(root, capsys, "export", "doc-1")
    lines = (doc / "work" / "distilled.md").read_text().splitlines()
    t1 = state.load(doc)[0]["themes"]["t1"]["name"]
    start = lines.index(f"## {t1}")
    assert lines[start + 2 : start + 4] == ["- Oil the gate hinge [1]", "- fix the gate latch [2]"]  # oldest first
    assert lines[lines.index("**[1]** Oil the gate hinge") + 2 :][:2] == ["- 1: oil the gate hinge", "- 2: oil the gate hinge today"]

    state.append(doc, {"who": "agent", "op": "rename", "group": "g1", "name": "gate"})
    code, out = run(root, capsys, "export", "doc-1", "--draft")
    assert out["lines"] == 3 and "- Oil the gate hinge (not confirmed) [1]" in (doc / "work" / "distilled.md").read_text()

    assert run(root, capsys, "later", "doc-1", "g1", "maybe")[0] == 1
    run(root, capsys, "later", "doc-1", "g1", "on")
    run(root, capsys, "later", "doc-1", "4", "on")  # undecided, so it is kept too
    code, out = run(root, capsys, "export", "doc-1", "--draft")
    assert (out["lines"], out["later"], out["undecided"]) == (4, 2, 0)
    lines = (doc / "work" / "distilled.md").read_text().splitlines()
    last = lines.index("## Later")
    assert max(i for i, l in enumerate(lines) if l.startswith("## ") and i < last) < last < lines.index("## What each line replaces")
    gate = [i for i, l in enumerate(lines) if l.startswith("- Oil the gate hinge")]
    assert len(gate) == 1 and last < gate[0] < lines.index("## What each line replaces")
    assert lines[gate[0]].startswith(f"- Oil the gate hinge (not confirmed) ({t1}) [")
    assert lines[lines.index(f"## {t1}") + 2 :][:2] == ["- fix the gate latch [1]", ""]

    run(root, capsys, "later", "doc-1", t1_id := next(iter(state.load(doc)[0]["themes"])), "on")
    assert state.read_log(doc / "work" / "log.jsonl")[-1]["theme"] == t1_id
    run(root, capsys, "export", "doc-1", "--draft")
    lines = (doc / "work" / "distilled.md").read_text().splitlines()
    assert f"## {t1}" not in lines
    latch = [i for i, l in enumerate(lines) if l.startswith(f"- fix the gate latch ({t1}) [")]
    assert len(latch) == 1 and lines.index("## Later") < latch[0] < lines.index("## What each line replaces")

    old = next(l for l in lines if l.startswith("- 3: "))
    run(root, capsys, "draft", "doc-1", "3", "Mend the back fence")
    run(root, capsys, "export", "doc-1", "--draft")
    lines = (doc / "work" / "distilled.md").read_text().splitlines()
    assert sum(l.startswith("- Mend the back fence") for l in lines) == 1 and old in lines  # the old text is still what it replaces

    assert run(root, capsys, "drop", "doc-1", t1_id, "not this year")[0] == 0
    assert state.read_log(doc / "work" / "log.jsonl")[-1]["theme"] == t1_id and t1_id not in state.load(doc)[0]["themes"]


def test_propose_can_take_themes_from_the_headings(root, capsys):
    items = root / "doc-1" / "items.jsonl"
    sections = ["Gate", "Gate", "Gate", "Errands", "Errands", None]
    items.write_text("".join(
        json.dumps({"n": n, "text": t, "detail": None, "section": s}) + "\n"
        for n, (t, s) in enumerate(zip(TEXTS, sections), 1)))
    code, out = run(root, capsys, "propose", "doc-1", "--themes-from-sections")
    assert code == 0
    assert (out["themes"], out["items_in_themes"], out["groups_across_sections"]) == (2, 5, 0)
    log = state.read_log(root / "doc-1" / "work" / "log.jsonl")
    assert [(e["name"], e["groups"], e["items"]) for e in log if e["op"] == "theme"] == [
        ("Gate", ["g1"], [3]), ("Errands", [], [4, 5])]


def test_a_group_across_two_headings_starts_in_no_theme(root, capsys):
    items = root / "doc-1" / "items.jsonl"
    sections = ["Gate", "Errands", "Gate", "Errands", "Errands", "Errands"]
    items.write_text("".join(
        json.dumps({"n": n, "text": t, "detail": None, "section": s}) + "\n"
        for n, (t, s) in enumerate(zip(TEXTS, sections), 1)))
    code, out = run(root, capsys, "propose", "doc-1", "--themes-from-sections")
    assert (out["items_in_no_theme"], out["groups_across_sections"]) == (2, 1)
    log = state.read_log(root / "doc-1" / "work" / "log.jsonl")
    assert [(e["name"], e["items"]) for e in log if e["op"] == "theme"] == [("Gate", [3]), ("Errands", [4, 5, 6])]


def test_an_unsorted_heading_starts_in_no_theme(root, capsys):
    items = root / "doc-1" / "items.jsonl"
    sections = ["Gate", "Gate", "Gate", "Errands", "Errands", "Leftovers"]
    items.write_text("".join(
        json.dumps({"n": n, "text": t, "detail": None, "section": s}) + "\n"
        for n, (t, s) in enumerate(zip(TEXTS, sections), 1)))
    code, out = run(root, capsys, "propose", "doc-1", "--themes-from-sections", "--unsorted", "Leftovers")
    assert (code, out["themes"], out["items_in_no_theme"]) == (0, 2, 1)
    log = state.read_log(root / "doc-1" / "work" / "log.jsonl")
    assert [e["name"] for e in log if e["op"] == "theme"] == ["Gate", "Errands"]


def test_add_numbers_new_items_and_never_reuses_an_undone_id(root, capsys):
    run(root, capsys, "propose", "doc-1")
    code, out = run(root, capsys, "add", "doc-1", "call the plumber", "post the letter")
    assert (code, out["logged"]["items"]) == (0, ["0.1", "0.2"])
    run(root, capsys, "undo", "doc-1")
    code, out = run(root, capsys, "add", "doc-1", "water the fern")
    assert out["logged"]["items"] == ["0.3"]
    code, out = run(root, capsys, "status", "doc-1")
    assert (out["undecided"], out["parts"], out["in_no_theme"]) == (5, 1, 2)
