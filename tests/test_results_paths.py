"""App view helpers that the main tests do not reach: two copies of one target,
the mod fingerprint's skipped entries, a mod without an id, and the edge rows of
the block and side-by-side views."""
import json
import os

import pdxaudit.config as config
from pdxaudit import results
from pdxaudit.report import Finding


def _change(**kw):
    base = {"kind": "vanilla_changed", "mark": "stale", "fid": "f" * 40, "since": "1.1",
            "first": None, "last": None, "cols": None, "anchor": None, "inside": False, "vanilla": None}
    base.update(kw)
    return base


def test_two_copies_of_one_target_keep_a_block_each():
    def finding(file):
        return Finding("override_vanilla_changed_mid", "x", f"{file}:1", "",
                       {"file": file, "line": 1, "lines": ["x = 1"], "changes": []},
                       {"target": "override:cat/x", "yours": "a", "vanilla": "b"}, "1.1")
    payload = results.build_payload([finding("a.txt"), finding("b.txt")])
    assert len(payload["blocks"]) == 2
    assert len({r["block"] for r in payload["records"]}) == 2


def test_the_fingerprint_leaves_out_skipped_broken_and_folder_entries(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "_CACHE", {"skip_dirs": ["wip"]})
    common = tmp_path / "in_game" / "common"
    (common / "wip").mkdir(parents=True)
    (common / "wip" / "w.txt").write_text("a = 1\n")
    (common / "kept.txt").write_text("a = 1\n")
    (common / "folder.txt").mkdir()
    os.symlink(common / "gone.txt", common / "broken.txt")
    assert list(results.mod_fingerprint(tmp_path)) == ["in_game/common/kept.txt"]


def test_a_mod_without_an_id_has_no_records_to_change(tmp_path):
    assert results.dismiss(tmp_path, [], ["abc"], "why")[0] == []
    assert results.undismiss(tmp_path, ["abc"])[0] == []
    assert results.store_views(tmp_path) == ([], [])


def test_undismissing_an_unknown_id_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    (tmp_path / "mod/.metadata").mkdir(parents=True)
    (tmp_path / "mod/.metadata/metadata.json").write_text(json.dumps({"id": "t"}))
    removed, errors = results.undismiss(tmp_path / "mod", ["abcdef12"])
    assert removed == [] and errors
    assert not (tmp_path / "data").exists()


def test_a_marked_change_with_no_place_and_no_vanilla_text_adds_no_row():
    block = {"line": 1, "lines": ["x = {", "}"], "changes": [_change(anchor=1)]}
    assert [r["text"] for r in results.block_rows(block)] == ["x = {", "}"]


def test_a_line_that_replaces_nothing_goes_before_a_replacement_at_the_same_place():
    base = ["x = {", "\ta = 1", "}"]
    block = {"line": 1, "lines": ["x = {", "\ta = 1", "\tb = 1", "}"],
             "vanilla_lines": ["x = {", "\ta = 2", "}"], "base_lines": base,
             "changes": [_change(mark=None, first=3, last=3)]}
    cells = [((r["left"] or {}).get("text"), (r["right"] or {}).get("text")) for r in results.side_rows(block)]
    assert cells == [("x = {", "x = {"), ("\ta = 1", "\ta = 1"), (None, "\tb = 1"), ("\ta = 2", None), ("}", "}")]
    assert all(r["mark"] is None for r in results.side_rows(block))


def test_flattening_passes_rows_that_hold_no_text():
    toggle = {"toggle": "definition · a.txt:1", "open": True, "rows": []}
    assert results.flatten_rows([toggle]) == [toggle]


def test_a_source_file_that_is_gone_says_to_run_again(tmp_path):
    rec = {"name": "thing", "data": {"sources": [{"how": "definition", "file": "gone.txt", "line": 1},
                                                 {"how": "definition", "file": "gone.txt", "line": 5}]}}
    rows = results.source_rows(rec, tmp_path)
    assert len(rows) == 2 and all("run the audits again" in r["rows"][0]["note"] for r in rows)
