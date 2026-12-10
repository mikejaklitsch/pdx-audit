"""Ledger paths that the main tests do not reach: one block view shared by two
renamed findings, informational findings among dismissals, ambiguous ids,
dismissals a run did not examine, and the oldest carried base."""
from pdxaudit import ledger
from pdxaudit.report import Finding


def _finding(location, data=None, kind="override_vanilla_changed_mid"):
    return Finding(kind, "x", location, "", data, {"target": "override:c/x", "yours": "a", "vanilla": "b"}, "1.1")


def test_two_findings_of_one_block_share_the_renamed_view():
    data = {"changes": []}
    a, b = _finding("m.txt:2", data), _finding("m.txt:5", data)
    data["changes"] = [{"fid": ledger.finding_id(a)}]
    out = ledger.distinct([a, b])
    assert out[0].data is out[1].data
    assert out[0].data["changes"][0]["fid"] in {ledger.finding_id(f) for f in out}


def test_dismiss_reads_only_actionable_findings():
    info, real = _finding("m.txt:1", kind="override_inject_context"), _finding("m.txt:2")
    state = ledger.empty_state()
    done, errors = ledger.dismiss(state, [info, real], [ledger.finding_id(real)[:8]], "why", "2026-10-30")
    assert len(done) == 1 and errors == []


def test_an_ambiguous_id_restores_nothing():
    state = ledger.empty_state()
    state["dismissed"] = {"abc1" + "0" * 36: {}, "abc2" + "0" * 36: {}}
    removed, errors = ledger.undismiss(state, ["abc"])
    assert removed == [] and "is ambiguous (2 dismissals match)" in errors[0]


def test_a_dismissal_the_run_did_not_examine_is_left_alone():
    state = ledger.empty_state()
    state["dismissed"] = {"f" * 40: {"finding": "gui_x"}}
    ledger.update_open(state, [], "1.1", covers=lambda e: e.get("finding") != "gui_x", produced=set())
    assert "gone" not in state["dismissed"]["f" * 40]


def test_the_oldest_base_of_a_target_is_carried():
    state = {"open": {"a": {"finding": "loc_changed", "target": "t", "base": "1.0"},
                      "b": {"finding": "loc_changed", "target": "t", "base": "1.2"}}}
    assert ledger.bases_from_state(state, ["1.0", "1.1", "1.2"]) == {"t": "1.0"}
