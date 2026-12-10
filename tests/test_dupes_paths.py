"""Duplicate audit paths that the main tests do not reach: paths outside the
script folders, comments and strings, a brace with no name, the vanilla cache on a
bad disk or a broken archive, unreadable mod files, and a copy that keeps every
name of vanilla's file."""
import io
from contextlib import redirect_stdout

from conftest import _write_tree, audit_args, build_tracker
from pdxaudit import dupes
from test_overrides_paths import _truncated_tar


def test_a_path_outside_common_and_events_has_no_type():
    assert dupes.type_of("in_game/gui/a.txt") is None


def test_a_hash_in_a_string_is_not_a_comment():
    assert dupes._code('a = "x # y" # note') == 'a = "x # y" '


def test_a_brace_with_no_name_opens_no_namespace():
    entries, keys = dupes.scan_script("{\n\ta = 1\n}\nb = { }\n")
    assert [n for _p, n, _l in entries] == ["b"] and keys == []


def test_the_vanilla_cache_survives_a_bad_file_a_bad_disk_and_a_broken_archive(tmp_path, monkeypatch):
    tr = build_tracker(tmp_path, [("1.0", {"in_game/common/a_types/a.txt": "x = { }\n",
                                           "in_game/gui/g.txt": "y = { }\n"})])
    h = tr.hashes["1.0"]
    assert dupes._cache_path(tr.repo, "no-such-commit") is None
    cache = dupes._cache_path(tr.repo, h)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text("{not json")
    data = dupes.vanilla_definitions(tr.repo, h)
    assert list(data["files"]) == ["in_game/common/a_types/a.txt"]
    blocker = tmp_path / "blocker"
    blocker.write_text("a file where the cache folder should be")
    monkeypatch.setattr(dupes, "cache_path", lambda repo, name: blocker / name)
    assert dupes.vanilla_definitions(tr.repo, h)["files"] == data["files"]
    monkeypatch.setattr(dupes, "_git_archive", lambda *a, **k: _truncated_tar())
    assert dupes.vanilla_definitions(tr.repo, h) == {"names": {}, "files": {}}


def test_an_unreadable_mod_file_is_skipped_and_a_full_copy_drops_nothing(tmp_path):
    v = "in_game/common/a_types/a.txt"
    tr = build_tracker(tmp_path, [("1.0", {v: "x = { }\ny = { }\n"})])
    mod = tmp_path / "mod"
    _write_tree(mod, {".metadata/metadata.json": '{"id": "t"}', v: "x = { a = 1 }\ny = { }\n"})
    (mod / "in_game/common/a_types/bad.txt").write_bytes(b"\xffz = { }\n")
    with redirect_stdout(io.StringIO()):
        found = dupes.run_dupes_audit(mod, tr.repo, tr.hashes["1.0"], "1.0 Test", audit_args())
    assert [f.kind for f in found if f.kind == "dupes_file_override_drops"] == []
