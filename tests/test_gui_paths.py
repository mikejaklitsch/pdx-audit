"""GUI audit paths that the main tests do not reach: escaped quotes and unbalanced
braces, files outside gui/ or unreadable, failed archives and caches, vanilla files
with bad braces, generated and mod-only definitions, and same-path files vanilla
added or removed."""
import io
from contextlib import redirect_stdout

import pytest

import pdxaudit.config as config
from conftest import _write_tree, audit_args, build_tracker, make_ctx
from pdxaudit import gui
from test_overrides_paths import _truncated_tar

G = "in_game/gui"


def test_an_escaped_quote_keeps_the_string_open():
    defs, clean = gui.parse_gui_defs('template a = {\n\ttext = "x \\" {"\n}\n')
    assert clean and [d["name"] for d in defs] == ["a"]


def test_unbalanced_braces_are_parsed_best_effort():
    assert gui.parse_gui_defs("template a = {\n}\n}\n")[1] is False
    assert gui.parse_gui_defs("template a = {\n")[1] is False




def test_gui_files_outside_gui_or_unreadable_are_left_out(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "_CACHE", {})
    _write_tree(tmp_path, {"in_game/common/x.gui": "template x {\n}\n", f"{G}/ok.gui": "template y {\n}\n"})
    (tmp_path / G / "bad.gui").write_bytes(b"\xfftemplate z {\n}\n")
    assert [rel for rel, _t in gui.mod_gui_files(tmp_path)] == [f"{G}/ok.gui"]


@pytest.mark.parametrize("raw", [b"", _truncated_tar()], ids=["empty", "broken"])
def test_a_failed_or_broken_archive_indexes_no_gui(tmp_path, monkeypatch, capsys, raw):
    monkeypatch.setattr(gui, "_git_archive", lambda *a, **k: raw)
    assert gui.build_gui_vanilla(str(tmp_path), "c", ["in_game"], "new") == ({}, {}, [])
    assert (" failed!" if not raw else " tar error!") in capsys.readouterr().err


def test_vanilla_files_with_bad_braces_are_listed_and_the_first_definition_wins(tmp_path):
    tr = build_tracker(tmp_path, [("1.0", {f"{G}/a.gui": "template t {\n\tx = 1\n}\n}\n",
                                           f"{G}/b.gui": "template t {\n\tx = 2\n}\n"})])
    defs, _files, bad = gui.build_gui_vanilla(tr.repo, tr.hashes["1.0"], ["in_game"])
    assert bad == ["in_game/gui/a.gui"] and defs[("in_game", "template", "t")][0] == "in_game/gui/a.gui"


def test_the_gui_cache_survives_a_bad_file_and_a_bad_disk(world, monkeypatch, tmp_path):
    assert gui._gui_cache_path(world.repo, "no-such-commit", ["in_game"]) is None
    cache = gui._gui_cache_path(world.repo, world.new, ["in_game"])
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text("{not json")
    first = gui.build_gui_vanilla_cached(world.repo, world.new, ["in_game"])
    assert gui.build_gui_vanilla_cached(world.repo, world.new, ["in_game"]) == first     # from the cache
    blocker = tmp_path / "blocker"
    blocker.write_text("a file where the cache folder should be")
    monkeypatch.setattr(gui, "cache_path", lambda repo, name: blocker / name)
    assert gui.build_gui_vanilla_cached(world.repo, world.new, ["in_game"]) == first


def test_windows_for_hashes_off_the_list_keep_every_commit():
    commits = [("c3", "3"), ("c2", "2"), ("c1", "1")]
    assert gui.commits_up_to(commits, "zz") == commits
    assert gui.version_window(commits, "c3", "zz") == list(reversed(commits))


def _audit(mod, tr, ctx=True):
    tags = list(tr.hashes)
    with redirect_stdout(io.StringIO()) as buf:
        found = gui.run_gui_audit(mod, tr.repo, tr.hashes[tags[0]], f"{tags[0]} Test", tr.hashes[tags[-1]],
                                  f"{tags[-1]} Test", audit_args(), make_ctx(tr.repo, tags[-1]) if ctx else None)
    return found, buf.getvalue()


def _mod(tmp_path, files):
    mod = tmp_path / "mod"
    _write_tree(mod, {".metadata/metadata.json": '{"id": "t"}', **files})
    return mod


def test_a_mod_without_gui_files_has_no_gui_findings(tmp_path):
    tr = build_tracker(tmp_path, [("1.0", {f"{G}/a.gui": "template t {\n}\n"})])
    assert _audit(_mod(tmp_path, {}), tr, ctx=False)[0] == []


def test_a_new_version_with_no_gui_stops_the_audit(tmp_path):
    tr = build_tracker(tmp_path, [("1.0", {f"{G}/a.gui": "template t {\n}\n"}),
                                  ("1.1", {"in_game/common/a.txt": "a = 1\n"})])
    with pytest.raises(SystemExit):
        _audit(_mod(tmp_path, {f"{G}/m.gui": "template t {\n}\n"}), tr)


def test_bad_braces_generated_and_mod_only_definitions(tmp_path, capsys):
    tr = build_tracker(tmp_path, [("1.0", {f"{G}/a.gui": "template t {\n}\n}\n"}),
                                  ("1.1", {f"{G}/a.gui": "template t {\n\tx = 1\n}\n}\n"})])
    mod = _mod(tmp_path, {f"{G}/gen.gui": "# AUTO-GENERATED\ntemplate t {\n}\n",
                          f"{G}/own.gui": "template mine {\n}\n}\n"})
    found, _out = _audit(mod, tr)
    assert [f.kind for f in found] == ["gui_generated"]
    err = capsys.readouterr().err
    assert "unbalanced braces in mod file in_game/gui/own.gui" in err
    assert "1 vanilla .gui file(s) have unbalanced braces" in err


def test_same_path_files_vanilla_added_or_removed_are_listed(tmp_path):
    tr = build_tracker(tmp_path, [("1.0", {f"{G}/old.gui": "template o {\n}\n", f"{G}/k.gui": "template k {\n}\n"}),
                                  ("1.1", {f"{G}/new.gui": "template n {\n}\n", f"{G}/k.gui": "template k {\n}\n"})])
    mod = _mod(tmp_path, {f"{G}/old.gui": "template o {\n}\n", f"{G}/new.gui": "template n {\n}\n"})
    found, out = _audit(mod, tr)
    assert sorted((f.kind, f.name, f.detail) for f in found) == [
        ("gui_file_review", f"{G}/new.gui", "vanilla added"), ("gui_file_review", f"{G}/old.gui", "vanilla removed")]
    assert "## Same-Path Files Vanilla Added or Removed (2)" in out
