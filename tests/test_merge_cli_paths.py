"""pdx-audit merge paths that the main tests do not reach: INJECT copies, a missing
formatter, plans that cannot be read or belong to another mod, JSON output, a mod
without an id, and rules that conflict, a stale entry, and a merge disposition."""
import json

import pytest

from conftest import _write_tree, build_tracker
from pdxaudit import merge_cli
from pdxaudit.merge_cli import main
from test_merge_cli import FE, LAW, V1, V2, _rules, _setup

INJ = "in_game/common/laws/inj.txt"


def _plan(common, tmp_path, *extra):
    plan = tmp_path / "plan.json"
    assert main(common + ["--dry-run", "--plan-out", str(plan), *extra]) == 0
    return plan, json.loads(plan.read_text(encoding="utf-8"))


def test_injects_whose_target_vanilla_changed_are_merged(tmp_path, monkeypatch):
    mod, common = _setup(tmp_path, monkeypatch, extra={
        INJ: "INJECT:law_a = {\n\tcost = 1\n}\n",
        "in_game/common/laws/gen.txt": "# AUTO-GENERATED\nINJECT:law_a = {\n\tx = 2\n}\n",
        "in_game/common/laws/open.txt": "INJECT:law_a = {\n\ty = 2\n"})
    _plan_path, plan = _plan(common, tmp_path)
    assert any(f["file"] == INJ for f in plan["files"])
    assert any(r["file"] == "in_game/common/laws/gen.txt" for r in plan["regenerate"])
    assert "could not be read" in str(plan["skipped"])


def test_an_inject_whose_target_vanilla_left_alone_is_not_a_copy(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    other = "law_b = {\n\tz = 1\n}\n"
    tr = build_tracker(tmp_path, [("1.0", {LAW: V1 + other}), ("1.1", {LAW: V2 + other})])
    mod = tmp_path / "mod"
    _write_tree(mod, {".metadata/metadata.json": '{"id": "t"}', INJ: "INJECT:law_b = {\n\tz = 2\n}\n"})
    plan = tmp_path / "plan.json"
    assert main(["--mod-root", str(mod), "--vanilla-repo", tr.repo, "--old", "1.0", "--new", "1.1",
                 "--dry-run", "--plan-out", str(plan)]) == 0
    assert json.loads(plan.read_text())["files"] == []


def test_a_missing_formatter_leaves_the_layout_to_the_user(tmp_path, monkeypatch):
    mod, common = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(merge_cli.shutil if hasattr(merge_cli, "shutil") else __import__("shutil"),
                        "which", lambda name: None)
    monkeypatch.setattr(merge_cli.Path, "home", lambda: tmp_path / "home")
    _path, plan = _plan(common, tmp_path)
    [f] = plan["files"]
    assert f["format"]["applied"] is False and "pdx-format is not installed" in f["format"]["why"]
    assert "pdx-format is not installed" in f["gathered"]["layout"]["why"]


def test_plans_that_cannot_be_read_or_belong_to_another_mod_are_refused(tmp_path, monkeypatch, capsys):
    mod, common = _setup(tmp_path, monkeypatch)
    (tmp_path / "bad.json").write_text("{not json")
    assert main(common + ["--apply", str(tmp_path / "bad.json")]) == 1
    assert "cannot read the plan" in capsys.readouterr().err
    plan_path, plan = _plan(common, tmp_path)
    plan["mod_root"] = str(tmp_path / "elsewhere")
    plan_path.write_text(json.dumps(plan))
    assert main(common + ["--apply", str(plan_path)]) == 1
    assert "the plan is for" in capsys.readouterr().err


def test_json_prints_the_plan_without_the_texts(tmp_path, monkeypatch, capsys):
    mod, common = _setup(tmp_path, monkeypatch)
    capsys.readouterr()
    assert main(common + ["--dry-run", "--json", "--plan-out", str(tmp_path / "p.json")]) == 0
    out = capsys.readouterr().out
    doc = json.loads(out[out.index("{"):])
    assert doc["files"] and "merged" not in doc["files"][0]


def test_a_mod_without_an_id_cannot_merge(tmp_path, monkeypatch, capsys):
    mod, common = _setup(tmp_path, monkeypatch)
    (mod / ".metadata/metadata.json").write_text("{}")
    assert main(common + ["--dry-run"]) == 1
    assert "has no id" in capsys.readouterr().err


def _rule(rid, disposition, **match):
    return {"id": rid, "system": "s", "reason": "why", "source": {"kind": "user"},
            "disposition": disposition, "match": match or {"mod_key": ["cost"]}}


@pytest.mark.parametrize("rules, action", [
    ([_rule("a", "keep_mod"), _rule("b", "take_vanilla")], "open"),
    ([_rule("m", "merge")], "take"),
], ids=["conflict", "merge"])
def test_rules_that_disagree_open_the_change_and_merge_takes_it(tmp_path, monkeypatch, rules, action):
    mod, common = _setup(tmp_path, monkeypatch)
    _rules(tmp_path, mod, rules)
    _path, plan = _plan(common, tmp_path)
    [cost] = [d for f in plan["files"] for d in f["decisions"] if d["path"][-1]["key"] == "cost"]
    assert cost["action"] == action


def test_own_text_that_closes_a_block_it_did_not_open_is_refused():
    assert merge_cli.own_problem("a = 1\n}\n") == "line 2 of your text closes a block that it did not open"


def test_restore_writes_a_file_that_is_not_there(tmp_path):
    merge_cli.restore_file(tmp_path / "new.txt", b"x")
    assert (tmp_path / "new.txt").read_bytes() == b"x"


def test_a_stale_entry_opens_its_change(monkeypatch):
    import types
    monkeypatch.setattr(merge_cli.intent, "attribute", lambda dev, it: types.SimpleNamespace(
        conflict=None, by="entry:e", disposition="keep_mod"))
    stale = set()
    assert merge_cli._apply_intent(None, {}, {"e": ("stale", "")}, "change", stale) == (merge_cli.merge.OPEN, "entry:e")
    assert stale == {"entry:e"}


def test_a_rule_that_selects_the_folder_owns_the_file():
    import types
    reg = types.SimpleNamespace(systems_of=lambda rel: [])
    it = {"rules": {"r": {"id": "r", "match": {"content": ["in_game/common/laws"]}}}}
    assert merge_cli.owner(FE, it, reg) == "rule r"


def test_no_vanilla_templates_write_no_cache():
    import types
    base = types.SimpleNamespace(gui_index=lambda point, roots: ({}, {}, []))
    assert merge_cli.vanilla_templates(base, "x") == {}


def test_runs_with_other_decisions_do_not_pair():
    from pdxaudit import merge
    d = merge.Decision([{"key": "a"}], "changed", merge.OPEN, line=1)
    op = merge.Op(0, 1, "x", "why", False, None)
    rows, ops = merge_cli.copy_parts([d], [op], [], [], {})
    assert rows[0]["take"] is None and ops == [[0, 1, "x", False, None, "why"]]


def test_the_changed_files_are_unknown_when_git_fails(tmp_path, monkeypatch):
    import types

    def boom(*a, **k):
        raise OSError("no git")
    monkeypatch.setattr("subprocess.run", boom)
    assert merge_cli._changed_since(tmp_path, "a", "b") is None
    answers = iter([0, 1])
    monkeypatch.setattr("subprocess.run", lambda *a, **k: types.SimpleNamespace(returncode=next(answers), stdout=""))
    assert merge_cli._changed_since(tmp_path, "a", "b") is None


def test_a_blame_cache_of_another_shape_is_empty_and_an_unwritable_one_is_skipped(tmp_path):
    (tmp_path / merge_cli.BlameCache.NAME).write_text("[]")
    assert merge_cli.BlameCache(tmp_path, "h").files == {}
    blocker = tmp_path / "blocker"
    blocker.write_text("a file where the folder should be")
    cache = merge_cli.BlameCache(blocker / "sub", "h")
    cache.put("a.txt", "s", {"1": "c"})
    cache.save()
    assert blocker.is_file()


def test_a_copy_that_was_not_merged_says_so():
    assert "cannot splice" in merge_cli._why_not({"kind": "not_merged"}, None)


def test_a_formatter_that_is_missing_or_refuses_leaves_the_layout(tmp_path, monkeypatch):
    import types
    files = [{"file": "a.yml", "merged": "x", "gathered": {"ours": "y", "layout": None}},
             {"file": "b.txt", "merged": "x", "gathered": {"ours": "y", "layout": None}}]

    def missing(texts):
        raise FileNotFoundError("pdx-format is not installed")
    monkeypatch.setattr(merge_cli, "FORMATTER", missing)
    merge_cli.lay_out(files)
    assert files[0]["format"]["why"] == "not a .txt or .gui file"
    assert files[1]["format"]["why"].startswith("pdx-format is not installed")
    exe = tmp_path / "pdx-format"
    exe.write_text("")
    monkeypatch.setattr("shutil.which", lambda name: str(exe))
    monkeypatch.setattr("subprocess.run", lambda *a, **k: types.SimpleNamespace(returncode=1, stderr="", stdout=""))
    assert merge_cli.pdx_format({"a": "x"}) == {"a": None}


def test_a_copy_is_found_near_its_line_or_not_at_all():
    import types
    text = "a = 1\nlaw_a = { x = 1 }\n"
    starts = merge_cli._line_starts(text)
    assert merge_cli._locate(text, types.SimpleNamespace(line=99, mod_text="law_a"), starts) is None
    assert merge_cli._locate(text, types.SimpleNamespace(line=1, mod_text="law_a = { x = 1 }"), starts) == 6
    assert merge_cli._locate(text, types.SimpleNamespace(line=1, mod_text="law_b"), starts) is None
    assert merge_cli._reads_as("ab", 0, "abc") is False


def test_the_text_report_lists_removed_lines_stale_entries_and_own_merges(capsys):
    f = {"file": "a.txt", "decisions": [], "open": 0, "choices": {"all": None},
         "removed_check": {"passed": False, "unexplained": [{"line": 3, "text": " x = 1\n"}]},
         "format": {"applied": True}, "diff": "", "stale_entries": ["entry:e1"],
         "own": [{"lines": [2, 4], "problem": "", "decisions": 1, "text": "a = 1\n"},
                 {"lines": [5, 5], "problem": "bad", "decisions": 0, "text": "b\n"}]}
    merge_cli._print({"files": [f], "regenerate": [], "skipped": []})
    out = capsys.readouterr().out
    assert "line 3 removed without a vanilla change: `x = 1`" in out
    assert "Stale entry entry:e1: run `pdx-audit intent confirm e1`" in out
    assert "Your custom merge for lines 2 to 4 (1 changes in it)" in out
    assert "Your custom merge for line 5 (NOT USED, bad)" in out


def test_a_text_after_the_write_that_no_node_held_is_a_fault():
    addr = {"identity": "law_a", "path": [{"key": "cost"}]}
    d = {"address": addr, "path": [{"key": "cost"}], "action": "take", "ours": "cost = 1", "theirs": "cost = 2",
         "kind": "changed", "line": 2}
    f = {"file": "a.txt", "decisions": [d], "merged": "law_a = {\n\tcost = 2\n}\n",
         "gathered": {"ours": "law_a = {\n\tcost = 1\n}\n", "copies": []}}
    after = {"files": [{"file": "a.txt", "decisions": [dict(d, ours="cost = 9")]}]}
    assert merge_cli.check_applied(after, [f]) == {"a.txt": ["after the write, the change at cost (line 2) is still a decision"]}
    after["files"][0]["decisions"][0]["ours"] = "cost = 2"
    assert merge_cli.check_applied(after, [f]) == {}


def test_choices_need_a_plan_with_its_gathered_parts(tmp_path, monkeypatch, capsys):
    mod, common = _setup(tmp_path, monkeypatch)
    plan_path, plan = _plan(common, tmp_path)
    for f in plan["files"]:
        del f["gathered"]
    plan_path.write_text(json.dumps(plan))
    capsys.readouterr()
    assert main(common + ["--apply", str(plan_path), "--choose", "accept"]) == 1
    assert "holds no gathered parts" in capsys.readouterr().err


def test_a_copy_that_does_not_read_as_the_audit_read_it_is_not_merged(tmp_path, monkeypatch):
    mod, common = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(merge_cli, "_locate", lambda text, copy, starts: None)
    _path, plan = _plan(common, tmp_path, "--choose", "accept")
    [f] = plan["files"]
    assert [d["kind"] for d in f["decisions"]] == ["not_merged"] and f["open"] == 1
    assert "does not read as the audit read it" in str(plan["skipped"])


def test_a_block_filter_skips_other_copies_and_removed_blocks(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    other = "law_b = {\n\tz = 1\n}\n"
    tr = build_tracker(tmp_path, [("1.0", {LAW: V1 + other}), ("1.1", {LAW: V2})])
    mod = tmp_path / "mod"
    _write_tree(mod, {".metadata/metadata.json": '{"id": "t"}',
                      FE: "REPLACE:law_a = {\n\tcost = 1\n\tx = 5\n}\nREPLACE:law_b = {\n\tz = 2\n}\n"})
    common = ["--mod-root", str(mod), "--vanilla-repo", tr.repo, "--old", "1.0", "--new", "1.1"]
    plan = tmp_path / "plan.json"
    assert main(common + ["--dry-run", "--plan-out", str(plan), "--block", "law_c"]) == 0
    assert json.loads(plan.read_text())["files"] == []
    assert main(common + ["--dry-run", "--plan-out", str(plan), "--block", "law_b"]) == 0
    assert [f["file"] for f in json.loads(plan.read_text())["files"]] == [FE]


def _gathered(text, copies=(), added=None, removed=()):
    return {"file": "a.txt", "gathered": {"ours": text, "copies": list(copies), "stale": [], "blame": {},
                                          "added": added or {"decisions": [], "inserts": []},
                                          "removed": list(removed)}}


def _copy(**kw):
    cp = {"start": 0, "size": 0, "ops": [], "decisions": [], "text": None, "name": "law_a", "line": 1,
          "base": "1.0", "first_line": 0, "inject": False}
    cp.update(kw)
    return cp


def _row(key="law_n", line=None):
    d = {"path": [{"key": key}], "kind": "added", "action": "take", "line": line}
    return {"d": d, "key": None, "take": ["take", None, ""], "keep": ["keep", None, ""]}


def test_a_merge_that_touches_another_definition_is_not_merged():
    text = "aaaa = 1\n"
    f = _gathered(text, [_copy(size=4, text="    ", ops=[[0, 4, "bbbb", False, None, "w"]])])
    m = merge_cli.file_edits(f, {"all": "take"})
    assert [d["kind"] for d in m["decisions"]] == ["not_merged"] and m["missed"] and m["edits"] == []


def test_an_addition_or_a_deletion_inside_a_merged_node_is_left_to_the_user():
    text = "law_a = {\n\tx = 1\n}\nlaw_b = 1\n"
    edit = [[0, len("law_a = {\n\tx = 1\n}"), "law_a = {\n\tx = 2\n}", False, None, "w"]]
    removed = dict(_row("law_a"), edit=[4, 12])
    f = _gathered(text, [_copy(size=len(text), ops=edit)],
                  {"decisions": [_row()], "inserts": [[5, "law_n = 1\n", 0]]}, [removed])
    m = merge_cli.file_edits(f, {"all": "take"})
    reasons = [d.get("reason", "") for d in m["decisions"]]
    assert any("falls inside a merged node" in r for r in reasons)
    assert any("overlaps a merged node" in r for r in reasons)
    assert len(m["missed"]) == 2


def test_an_own_text_that_holds_part_of_a_change_cannot_go_in():
    d = {"action": "take"}
    m = {"edits": [], "decisions": [d], "spans": [(d, [[0, 2], [5, 9]])]}
    assert merge_cli.own_check(m, 0, 3) == "a change in it also edits text outside it"


def test_an_own_text_that_touches_no_change_and_cannot_go_in_is_its_own_decision():
    f = _gathered("a = 1\nb = 2\n")
    merge_cli._build_file(f, {"own": [{"span": [0, 5], "text": "a = {"}]})
    [d] = f["decisions"]
    assert d["kind"] == "own_text" and d["action"] == "open" and f["own"][0]["problem"]


def test_a_line_without_one_block_has_no_block_to_delete_and_comments_go_with_a_block():
    assert merge_cli._block_at("a = 1\n", 1) is None
    assert merge_cli._comment_start("x = 1\n# one\n# two\nlaw = {}\n", 18) == 6


def _finding(kind, **kw):
    import types
    f = dict(location="in_game/common/laws/a.txt:3", name="law_a", key={}, kind=kind, since="1.1",
             detail="10 lines changed", base="1.0")
    f.update(kw)
    return types.SimpleNamespace(**f)


def test_whole_copies_skip_other_files_unreadable_copies_and_bulk_changes(tmp_path):
    skipped = []
    findings = [_finding("override_unreadable"), _finding("file_bulk_changed"),
                _finding("override_orphaned", location="in_game/common/laws/other.txt:1")]
    out = merge_cli._whole_copies(tmp_path, findings, ["1.0", "1.1"], "1.0", {"in_game/common/laws/a.txt"}, None,
                                  {"rules": {}, "entries": {}}, {}, None, skipped)
    assert out == {}
    assert [w.split(" ", 3)[:3] for _f, w in skipped] == [["the", "audit", "could"], ["law_a", "is", "too"]]


def test_a_removed_copy_that_is_not_one_block_stays_open_when_taken(tmp_path):
    import types
    (tmp_path / "a.txt").write_text("a = 1\n")
    reg = types.SimpleNamespace(systems_of=lambda rel: [])
    out = {}
    merge_cli.removed_copy(tmp_path, out, "a.txt", "a", 1, "replace", "x/a", "x", "1.1", False,
                           {"rules": {}, "entries": {}}, {}, reg, "1.0")
    [row] = out["a.txt"][0]
    assert row["edit"] is None and row["take"][0] == "open" and "not a single top-level block" in row["take"][2]


def test_a_pinned_empty_base_reads_vanilla_as_added():
    import types
    c = types.SimpleNamespace(tags=["1.0", "1.1"], versions=["a = 1", "a = 2"])
    assert merge_cli._based(c, "1.0", merge_cli.NO_BASE) == (c, merge_cli.NO_BASE, "", "a = 2", ["a = 1"])


def test_new_definitions_skip_unchanged_names_names_held_elsewhere_and_unreadable_blobs(tmp_path, monkeypatch):
    from pdxaudit import intent
    from pdxaudit.base import VanillaBase
    from pdxaudit.ledger import empty_state
    from pdxaudit.tracker import get_commits
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    c = "in_game/common/laws/c.txt"
    a = "law_a = {\n\tx = 1\n}\n"
    old_c = "law_c = {\n\tx = 1\n}\n"
    tr = build_tracker(tmp_path, [("1.0", {LAW: a, c: old_c}),
                                  ("1.1", {LAW: a + "law_new = {\n\ty = 1\n}\n", c: "# a note\n" + old_c})])
    mod = tmp_path / "mod"
    _write_tree(mod, {".metadata/metadata.json": '{"id": "t"}', LAW: a, c: old_c, FE: "law_new = {\n\ty = 2\n}\n"})
    base = VanillaBase(tr.repo)
    commits = get_commits(tr.repo)
    new_hash = commits[0][0]
    it = intent.of(empty_state())
    reg = merge_cli.registry(mod)

    def run(old_tag="1.0"):
        skipped = []
        return merge_cli._new_definitions(mod, base, commits, new_hash, old_tag, None, None, reg, {}, it, {},
                                          skipped), skipped
    assert run() == ({}, [])
    with pytest.raises(ValueError, match="--old 9.9"):
        run("9.9")
    monkeypatch.setattr(base, "blobs", lambda ids: {})
    assert "git could not read" in str(run()[1])
    plan = merge_cli.plan(mod, VanillaBase(tr.repo), commits, "1.0", new_hash, commits[0][1], it)
    assert plan["files"] == []


def test_a_plan_with_stale_entries_is_not_written(tmp_path, monkeypatch, capsys):
    mod, common = _setup(tmp_path, monkeypatch)
    plan_path, plan = _plan(common, tmp_path, "--choose", "accept")
    plan["files"][0]["stale_entries"] = ["entry:e"]
    plan_path.write_text(json.dumps(plan))
    capsys.readouterr()
    assert main(common + ["--apply", str(plan_path)]) == 1
    assert "it uses stale entries" in capsys.readouterr().err
