"""Localization paths that the main tests do not reach: lines that look like a
header or an entry but are not, unreadable mod files, a version with no .yml, a
mod with no localization, and keys carried from an earlier base."""
import io
import types
from contextlib import redirect_stdout

from conftest import _write_tree, build_tracker, make_ctx
from pdxaudit import loc

YML = "main_menu/localization/english/v_l_english.yml"


def test_lines_that_only_look_like_a_header_or_an_entry_are_skipped():
    text = 'l_english:\n my_l_key:0 "kept"\n # a "quoted" comment\n'
    assert list(loc.loc_entries(text)) == [("english", "my_l_key", "kept", 2)]


def test_an_unreadable_mod_localization_file_is_left_out(tmp_path):
    (tmp_path / "main_menu/localization/english").mkdir(parents=True)
    (tmp_path / YML).write_bytes(b"\xffl_english:\n")
    assert loc.mod_loc_files(tmp_path) == []


def test_a_version_with_no_localization_reads_nothing(tmp_path, monkeypatch, capsys):
    tr = build_tracker(tmp_path, [("1.0", {"in_game/common/a.txt": "a = 1\n"})])
    assert loc.build_loc_vanilla(tr.repo, tr.hashes["1.0"], set(), "old") == {}
    assert " failed!" in capsys.readouterr().err
    tr2 = build_tracker(tmp_path / "two", [("1.0", {YML: 'l_english:\n K:0 "a"\n'})])
    monkeypatch.setattr(loc, "read_blobs", lambda repo, ids: {})
    assert loc.build_loc_vanilla(tr2.repo, tr2.hashes["1.0"], {("english", "K")}) == {}


def test_a_mod_with_no_localization_files_has_no_findings(tmp_path, capsys):
    ctx = types.SimpleNamespace(scanned={})
    assert loc.run_loc_audit(tmp_path, "repo", "a", "", "b", "", types.SimpleNamespace(block=None), ctx) == []
    assert ctx.scanned["loc"] == 0 and "No mod .yml localization files found." in capsys.readouterr().err


def test_carried_keys_vanilla_never_changed_since_their_base_date_at_the_new_version(tmp_path):
    v = 'l_english:\n K_A:0 "a"\n K_B:0 "b"\n'
    tr = build_tracker(tmp_path, [("1.0", {YML: v}), ("1.1", {YML: v}), ("1.2", {YML: v})])
    mod = tmp_path / "mod"
    _write_tree(mod, {".metadata/metadata.json": '{"id": "t"}',
                      "main_menu/localization/english/m_l_english.yml": 'l_english:\n K_A:0 "x"\n K_B:0 "y"\n'})
    ctx = make_ctx(tr.repo, "1.2", bases={loc.loc_target(("english", "K_A")): "1.0",
                                          loc.loc_target(("english", "K_B")): "1.0"})
    with redirect_stdout(io.StringIO()) as buf:
        found = loc.run_loc_audit(mod, tr.repo, tr.hashes["1.1"], "", tr.hashes["1.2"], "",
                                  types.SimpleNamespace(block=None), ctx)
    assert found == [] and buf.getvalue().splitlines()[1] == ""
