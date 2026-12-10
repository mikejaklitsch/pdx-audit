"""`pdx-audit intent` commands that the main test does not reach: show, add,
confirm, check, baseline, seed, the text list, and the errors of each."""
import json
import subprocess

import pytest

from pdxaudit.intent_cli import main
from test_intent import _dev, _rule, _world


@pytest.fixture
def intent_cli(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    mod, copies, devs = _world(tmp_path)
    repo = next(str(p) for p in (tmp_path / "vanilla-tracker" / "repo.git", tmp_path / "Europa Universalis V")
                if p.exists())

    def run(*argv, repo_arg=repo, mod_arg=mod):
        code = main(["--mod-root", str(mod_arg), "--vanilla-repo", repo_arg, *argv])
        out = capsys.readouterr()
        return code, out.out, out.err
    run.mod, run.devs, run.tmp = mod, devs, tmp_path
    return run


def _add_rule(run, **kw):
    path = run.tmp / "rule.json"
    path.write_text(json.dumps(_rule(**kw)))
    assert run("add-rule", str(path))[0] == 0


def _cost_finding(run):
    return _dev(run.devs, mod_key="cost", copy="replace").finding


def test_a_new_version_the_tracker_lacks_or_an_empty_tracker_stops(intent_cli):
    with pytest.raises(SystemExit) as e:
        intent_cli("--new", "9.9", "list")
    assert e.value.code == 2
    empty = intent_cli.tmp / "empty.git"
    subprocess.run(["git", "init", "--bare", "-q", str(empty)], check=True)
    with pytest.raises(SystemExit) as e:
        intent_cli("list", repo_arg=str(empty))
    assert e.value.code == 1


def test_a_mod_without_an_id_has_no_intent_store(intent_cli, tmp_path):
    (tmp_path / "noid/.metadata").mkdir(parents=True)
    (tmp_path / "noid/.metadata/metadata.json").write_text("{}")
    code, _out, err = intent_cli("list", mod_arg=tmp_path / "noid")
    assert code == 1 and "metadata.json has no id" in err


def test_show_prints_a_rule_and_refuses_an_unknown_id(intent_cli):
    _add_rule(intent_cli)
    code, out, _err = intent_cli("show", "provisions.food_cancels")
    assert code == 0 and json.loads(out)["system"] == "provisions"
    assert intent_cli("show", "nope")[0] == 1


def test_removing_an_unknown_id_and_adding_a_bad_rule_are_errors(intent_cli):
    assert intent_cli("remove", "nope")[0] == 1
    path = intent_cli.tmp / "bad.json"
    path.write_text(json.dumps([_rule(system="no_such_system")]))
    code, _out, err = intent_cli("add-rule", str(path))
    assert code == 1 and "no_such_system is not a system" in err


def test_accept_adds_a_candidate_with_a_disposition_and_a_reason(intent_cli):
    prop = intent_cli.tmp / "prop.json"
    assert intent_cli("propose", "--out", str(prop))[0] == 0
    doc = json.loads(prop.read_text())
    doc["candidates"][0]["record"].update(disposition="keep_mod", reason="design", system="economy")
    prop.write_text(json.dumps(doc))
    code, out, _err = intent_cli("accept", str(prop), "--only", "c1")
    assert code == 0 and out.startswith("Added c1 as ")


def test_check_lists_the_open_deviations_in_text_and_json(intent_cli):
    code, out, _err = intent_cli("check", "--changed")
    assert code == 0 and out.strip() == "No files to check."
    code, out, _err = intent_cli("--json", "check", "--changed")
    assert json.loads(out)["findings"] == []
    code, out, _err = intent_cli("check")
    assert code == 1 and "deviations explained" in out.splitlines()[-1]
    code, out, _err = intent_cli("--json", "check")
    assert code == 1 and json.loads(out)["vanilla"] == "1.1"


def test_a_baseline_exempts_what_nothing_explains(intent_cli):
    code, out, _err = intent_cli("baseline", "--set")
    assert code == 0 and out.startswith("Set the baseline at 1.1:")
    assert intent_cli("check")[0] == 0


def test_the_text_list_shows_rules_entries_and_filters(intent_cli):
    code, out, _err = intent_cli("list")
    assert code == 0 and out.strip() == "The intent store has no rules and no entries."
    _add_rule(intent_cli)
    finding = _cost_finding(intent_cli)
    assert intent_cli("add", "--finding", finding[:10], "--disposition", "keep_mod", "--system", "economy",
                      "--reason", "kept", "--source", "note:1")[0] == 0
    out = intent_cli("list")[1]
    assert out.startswith("rule  provisions.food_cancels  [provisions] keep_mod, covers 1")
    assert "entry e-" in out and "[economy] keep_mod, recorded" in out
    assert "rule " not in intent_cli("list", "--state", "recorded")[1]
    assert "entry" not in intent_cli("list", "--system", "provisions")[1]


def test_add_needs_one_matching_finding_and_a_known_source(intent_cli):
    common = ["--disposition", "keep_mod", "--system", "economy", "--reason", "kept"]
    code, _out, err = intent_cli("add", "--finding", "zzzz", *common)
    assert code == 1 and "no current finding has id zzzz" in err
    code, _out, err = intent_cli("add", "--finding", _cost_finding(intent_cli), "--disposition", "keep_mod",
                                 "--system", "economy", "--reason", "kept", "--source", "bogus:1")
    assert code == 1 and "the source kind is one of" in err


def test_confirm_takes_an_entry_as_it_reads_now(intent_cli):
    assert intent_cli("confirm", "e-nope")[0] == 1
    finding = _cost_finding(intent_cli)
    intent_cli("add", "--finding", finding, "--disposition", "keep_mod", "--system", "economy", "--reason", "kept")
    code, out, _err = intent_cli("confirm", f"e-{finding[:8]}")
    assert code == 0 and out.startswith(f"Confirmed e-{finding[:8]} as the node reads at ")


def test_seed_writes_candidates_from_dismissals_a_keep_file_and_rules(intent_cli):
    keep = intent_cli.tmp / "keep.txt"
    keep.write_text("law_a.modifier   provisions: goods output\nlaw_z.x  gone\n")
    rules = intent_cli.tmp / "rules.json"
    rules.write_text(json.dumps([_rule()]))
    out_file = intent_cli.tmp / "seed.json"
    code, out, err = intent_cli("seed", "--dismissals", "--keep-file", str(keep), "--rules", str(rules),
                                "--out", str(out_file))
    assert code == 0 and out.startswith("Wrote 2 candidate(s)")
    assert "no deviation matches the keep line law_z.x" in err
