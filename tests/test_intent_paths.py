"""Intent store paths that the main tests do not reach: rule and entry
validation, raw nodes, addresses that do not resolve, inject entries, the
deviation cache on a bad disk, and the rows of vanilla's added statements."""
import json

import pytest

from conftest import _write_tree, build_tracker
from pdxaudit import diff3, intent
from pdxaudit.base import VanillaBase
from pdxaudit.ledger import empty_state
from pdxaudit.tracker import get_commits
from test_intent import _dev, _world

LAW = "in_game/common/laws/l.txt"


def _rule(**match):
    return {"id": "r", "system": "s", "reason": "why", "source": {"kind": "user"}, "match": match}


def _entry(**kw):
    e = {"id": "e", "system": "s", "reason": "why", "source": {"kind": "user"}, "disposition": "keep_mod",
         "address": {"identity": "x", "path": []}}
    e.update(kw)
    return e


@pytest.mark.parametrize("rule, error", [
    (dict(_rule(), match={}), "needs a match"),
    (_rule(vanilla_absent="yes"), "vanilla_absent is true or false"),
    (_rule(vanilla_key="cost"), "is a list of strings"),
    (_rule(audit=["nonsense"]), "audit is one of"),
    (_rule(vanilla_key=["re:("]), "bad pattern"),
])
def test_a_bad_rule_is_refused(rule, error):
    with pytest.raises(intent.IntentError, match=error):
        intent.validate_rule(rule)


def test_a_rule_can_match_an_absent_vanilla_node():
    intent.validate_rule(_rule(vanilla_absent=True))


@pytest.mark.parametrize("entry, error", [
    (_entry(disposition=None), "needs a disposition"),
    (_entry(scope="everything"), "scope is node or subtree"),
    (_entry(address={"identity": "x"}), "needs an address"),
    (_entry(source={"kind": "rumour"}), "the source kind is one of"),
])
def test_a_bad_entry_is_refused(entry, error):
    with pytest.raises(intent.IntentError, match=error):
        intent.validate_entry(entry)


def test_an_inverted_switch_reads_as_its_raw_text():
    [node] = diff3.nodes("inverted_switch = {\n\ttrigger = x\n\ta = { b = 1 }\n}")
    assert intent.canon(node) == "inverted_switch = { trigger = x a = { b = 1 } }"


def test_an_address_that_leaves_the_tree_resolves_to_nothing():
    top = diff3.nodes("a = { b = 1 }\nc = 2")
    far = diff3.nodes("z = 1\n" * 20 + "y = 1")[-1]
    assert intent.chain(top, far) is None
    assert intent.chain([], top[0]) is None
    assert intent.resolve(top, [{"key": "c"}, {"key": "d"}], diff3.SCRIPT) == (None, False)


def test_an_address_level_matched_by_key_alone_is_loose():
    top = diff3.nodes("a = { b = 1 }")
    node, loose = intent.resolve(top, [{"key": "a", "val": "something else"}], diff3.SCRIPT)
    assert node is top[0] and loose is True


def test_a_node_scope_covers_only_its_own_path():
    assert intent.covers([{"key": "a"}], [{"key": "a"}], "node")
    assert not intent.covers([{"key": "a"}], [{"key": "a"}, {"key": "b"}], "node")


def test_a_bad_deviation_cache_reads_as_empty_and_an_unwritable_one_is_skipped(tmp_path):
    bad = tmp_path / "devs.json"
    bad.write_text("{not json")
    assert intent._read_cache(bad) == {}
    blocker = tmp_path / "blocker"
    blocker.write_text("a file where the cache folder should be")
    intent._write_cache(blocker / "devs.json", {"a": 1})
    assert blocker.is_file()


def test_an_entry_for_another_node_or_a_shorter_path_does_not_explain(tmp_path):
    _mod, copies, devs = _world(tmp_path)
    dev = _dev(devs, mod_key="cost", copy="replace")
    long = intent.entry_from(dev, "long", "economy", "r", {"kind": "user"}, "keep_mod")
    short = intent.entry_from(dev, "short", "economy", "r", {"kind": "user"}, "take_vanilla", depth=1)
    other = dict(long, id="other", address={"identity": "elsewhere", "path": []})
    state = {"rules": {}, "entries": {"long": long, "short": short, "other": other}}
    assert intent.attribute(dev, state).by == "entry:long"


def test_inject_entries_take_their_state_from_the_inject_deviation(tmp_path):
    _mod, copies, devs = _world(tmp_path)
    dev = _dev(devs, copy="inject", mod_key="upkeep")
    entry = intent.seal(intent.entry_from(dev, "inj", "economy", "r", {"kind": "user"}, "keep_mod"), copies, devs)
    assert entry["seen"]["mod_sig"] == intent.digest(dev.mod_text)
    moved = dict(entry, id="moved", seen=dict(entry["seen"], vanilla_sig="old"))
    gone = dict(entry, id="gone", address={"identity": dev.identity, "path": [{"key": "nothing"}]})
    state = {"rules": {}, "entries": {"inj": entry, "moved": moved, "gone": gone}}
    states = intent.entry_states(state, copies, devs)
    assert states["inj"] == ("recorded", "") and states["moved"] == ("stale", "vanilla changed")
    assert states["gone"][0] == "lost"
    assert intent.seal(dict(gone, seen=None), copies, devs)["seen"] is None


def test_an_entry_whose_node_is_gone_on_both_sides_is_lost(tmp_path):
    _mod, copies, devs = _world(tmp_path)
    dev = _dev(devs, mod_key="cost", copy="replace")
    entry = intent.entry_from(dev, "e", "economy", "r", {"kind": "user"}, "keep_mod")
    entry["address"]["path"] = [{"key": "law_a"}, {"key": "no_such_key"}]
    states = intent.entry_states({"rules": {}, "entries": {"e": entry}}, copies, devs)
    assert states["e"] == ("lost", "the node is gone on both sides")


def _devs(tmp_path, v1, v2, mod_text, path=LAW, mod_path="in_game/common/laws/fe.txt"):
    tr = build_tracker(tmp_path, [("1.0", {path: v1}), ("1.1", {path: v2})])
    mod = tmp_path / "mod"
    _write_tree(mod, {".metadata/metadata.json": '{"id": "t"}', mod_path: mod_text})
    commits = get_commits(tr.repo)
    return intent.run_collect(mod, VanillaBase(tr.repo), commits, *commits[0])[1]


def test_a_statement_vanilla_added_first_in_a_block_sits_at_the_block(tmp_path):
    v1 = "law_a = {\n\tx = 1\n}\n"
    v2 = "law_a = {\n\tnew = 1\n\tx = 1\n}\n"
    devs = _devs(tmp_path, v1, v2, "REPLACE:law_a = {\n\tx = 1\n}\n")
    added = _dev(devs, vanilla_key="new")
    assert added.line == 1


def test_a_comment_above_your_statement_is_its_comment(tmp_path):
    v1 = "law_a = {\n\tcost = 1\n}\n"
    devs = _devs(tmp_path, v1, v1, "REPLACE:law_a = {\n\t# cheaper for balance\n\tcost = 0\n}\n")
    assert _dev(devs, mod_key="cost").comment == "cheaper for balance"




def test_an_inject_that_matches_vanilla_adds_nothing(tmp_path):
    v = "law_a = {\n\tcost = 1\n\tx = 1\n}\n"
    assert _devs(tmp_path, v, v, "INJECT:law_a = {\n\tcost = 1\n}\n") == []


def test_an_unclosed_inject_adds_nothing(tmp_path):
    v = "law_a = {\n\tcost = 1\n}\n"
    assert _devs(tmp_path, v, v, "INJECT:law_a = {\n\tcost = 2\n") == []
