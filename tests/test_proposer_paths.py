"""Proposer and lint-gate paths that the main tests do not reach: the notes
folder and its files, blame on a git mod, rule candidates for a group, seeds that
match nothing, the default proposal folder, and rule conflicts and bans."""
import json
import subprocess
import types

from conftest import _write_tree, build_tracker
from pdxaudit import intent, intent_check, proposer, session
from pdxaudit.base import VanillaBase
from pdxaudit.ledger import empty_state
from pdxaudit.tracker import get_commits
from test_intent import _dev, _rule, _world

LAW = "in_game/common/laws/l.txt"


def test_the_notes_folder_comes_from_pdx_maint_when_it_answers(tmp_path, monkeypatch):
    notes = tmp_path / "notes"
    notes.mkdir()
    monkeypatch.setattr(proposer.subprocess, "run", lambda *a, **k: types.SimpleNamespace(
        returncode=0, stdout=str(notes / "0001-a.md")))
    assert proposer.notes_dir(tmp_path) == notes

    def missing(*a, **k):
        raise OSError("no pdx-maint")
    monkeypatch.setattr(proposer.subprocess, "run", missing)
    assert proposer.notes_dir(tmp_path) is None


def test_notes_read_their_front_matter_and_skip_superseded_and_unreadable_ones(tmp_path):
    (tmp_path / "0007-plain.md").write_text("- a plain note\n", encoding="utf-8")
    (tmp_path / "0008-meta.md").write_text("---\nid: 8\ntitle: Food\nno colon here\n---\nbody\n",
                                           encoding="utf-8")
    (tmp_path / "0009-old.md").write_text("---\nstatus: superseded\n---\nold\n", encoding="utf-8")
    (tmp_path / "0010-folder.md").mkdir()
    notes = proposer.read_notes(tmp_path)
    assert [(n["id"], n["title"]) for n in notes] == [("7-plain", ""), ("8", "Food")]
    assert notes[1]["body"] == "\nbody\n"


def test_no_name_and_no_lines_find_nothing(tmp_path, monkeypatch):
    assert proposer.note_lines([{"id": "1", "body": "x"}], "") == []
    assert proposer._blame_file(tmp_path, "a.txt", []) == {}

    def timeout(*a, **k):
        raise subprocess.TimeoutExpired("git", 1)
    monkeypatch.setattr(proposer.subprocess, "run", timeout)
    assert proposer._blame_file(tmp_path, "a.txt", [1]) == {}


def test_blame_skips_unreadable_files_and_reuses_its_answers_in_a_run(tmp_path):
    (tmp_path / "bad.txt").write_bytes(b"\xff\n")
    (tmp_path / "a.txt").write_text("x = 1\n")
    with session.run():
        assert proposer.blame_many(tmp_path, {"bad.txt": {1}}) == {}
        first = proposer.blame_many(tmp_path, {"a.txt": {1}})
        assert proposer.blame_many(tmp_path, {"a.txt": {1}}) == first


def test_a_proposal_on_a_git_mod_cites_the_commit_of_each_line(tmp_path, monkeypatch):
    mod, copies, devs = _world(tmp_path)
    env = dict(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@e", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@e")
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "Keep the old cost"]):
        subprocess.run(["git", "-C", str(mod), *args], check=True, capture_output=True)
    cands = proposer.propose(mod, copies, devs, empty_state(), [], "2026-10-02", system="provisions")
    assert cands and all(m["identity"].endswith("/law_a") for c in cands for m in c["members"])
    assert any(e["subject"] == "Keep the old cost" for c in cands for e in c["evidence"]["commits"])


def test_a_group_of_like_deviations_is_one_rule_candidate(tmp_path):
    v = "law_a = {\n\tcost = 1\n}\nlaw_b = {\n\tcost = 1\n}\n"
    tr = build_tracker(tmp_path, [("1.0", {LAW: v}), ("1.1", {LAW: v})])
    mod = tmp_path / "mod"
    _write_tree(mod, {".metadata/metadata.json": '{"id": "t"}', "in_game/common/laws/fe.txt":
                      "REPLACE:law_a = {\n\tcost = 5\n}\nREPLACE:law_b = {\n\tcost = 5\n}\n"})
    commits = get_commits(tr.repo)
    copies, devs = intent.run_collect(mod, VanillaBase(tr.repo), commits, *commits[0])
    [cand] = proposer.propose(None, copies, devs, empty_state(), [], "2026-10-02")
    assert cand["type"] == "rule" and cand["selects"] == 2
    assert cand["record"]["match"]["vanilla_key"] == ["cost"] and cand["record"]["id"].startswith("system.cost_")


def test_a_common_prefix_stops_at_the_first_difference():
    assert proposer._common_prefix([]) == []
    assert proposer._common_prefix([[1, 2, 3], [1, 4, 3]]) == [1]


def test_seeds_skip_odd_keep_lines_and_keep_a_rule_reason_without_its_note_line(tmp_path):
    _mod, copies, devs = _world(tmp_path)
    keep = tmp_path / "keep.txt"
    keep.write_text("justoneword\n")
    assert proposer.seed_keep_file(copies, devs, keep, "2026-10-02") == ([], [])
    rules = tmp_path / "rules.json"
    rules.write_text(json.dumps([dict(_rule(reason=""), reason_from="no such words"),
                                 dict(_rule(id="given"), reason_from="ignored")]))
    cands = proposer.seed_rules(devs, rules, [{"id": "176", "title": "", "body": "- other text\n"}])
    assert [c["record"]["reason"] for c in cands] == ["", "Provisions are the only food."]


def test_a_proposal_goes_to_the_store_folder_by_default(tmp_path):
    path = proposer.write([], tmp_path, "t", "1.1")
    assert path.parent == tmp_path / "proposals" and json.loads(path.read_text())["candidates"] == []


def test_accept_refuses_another_file_and_adds_every_rule_candidate(tmp_path):
    other = tmp_path / "other.json"
    other.write_text(json.dumps({"kind": "something else"}))
    assert proposer.accept(empty_state(), other)[1] == [f"{other} is not a pdx-audit proposal"]
    rule = dict(_rule(), disposition="keep_mod")
    path = proposer.write([{"type": "rule", "record": rule}], tmp_path, "t", "1.1", tmp_path / "p.json")
    state = empty_state()
    assert proposer.accept(state, path) == ([("c1", "provisions.food_cancels")], [])
    assert "provisions.food_cancels" in intent.of(state)["rules"]


def test_the_gate_reports_rule_conflicts_bans_and_entries_without_a_place(tmp_path):
    mod, copies, devs = _world(tmp_path)
    it = intent.of(empty_state())
    it["rules"] = {"a": dict(_rule(id="a"), disposition="keep_mod"),
                   "b": dict(_rule(id="b"), disposition="take_vanilla"),
                   "ban": dict(_rule(id="ban", match={"mod_key": ["cost"]}), disposition="banned")}
    cost = _dev(devs, mod_key="cost", copy="replace")
    kept = intent.seal(intent.entry_from(cost, "kept", "economy", "r", {"kind": "user"}, "keep_mod"), copies, devs)
    gone = dict(kept, id="gone", address={"identity": "nowhere", "path": []})
    it["entries"] = {"kept": kept, "gone": gone}
    it["rules"]["ban"]["match"] = {"vanilla_key": ["upkeep"]}
    order = ["1.0", "1.1"]
    it["baseline"] = {"vanilla": "1.1", "deviations": []}
    res = intent_check.check(it, copies, devs, order)
    kinds = {f["type"] for f in res["findings"]}
    assert {"rule_conflict", "banned", "lost"} <= kinds
    assert "nowhere: entry gone is lost: the copy or the node is gone" in intent_check.lines(res)
