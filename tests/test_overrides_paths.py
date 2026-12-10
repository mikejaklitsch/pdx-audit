"""Override and dependency audit paths that the end-to-end tests do not reach:
skipped and unreadable mod files, failed archives and caches, targets vanilla
defines only nested or not at all, and the forms of the INJECT report."""
import io
import tarfile
from contextlib import redirect_stdout

import pytest

import pdxaudit.config as config
from conftest import _write_tree, audit_args, build_tracker, make_ctx
from pdxaudit import overrides
from pdxaudit.base import VanillaBase
from pdxaudit.report import Finding

CAT = "in_game/common/building_types"


def _audit(mod, tr, old, new, ctx=True, **kw):
    with redirect_stdout(io.StringIO()) as buf:
        findings = overrides.run_override_audit(
            mod, tr.repo, tr.hashes[old], f"{old} Test", tr.hashes[new], f"{new} Test",
            audit_args(**kw), make_ctx(tr.repo, new) if ctx else None)
    return findings, buf.getvalue()


def _mod(tmp_path, files):
    mod = tmp_path / "mod"
    _write_tree(mod, {".metadata/metadata.json": '{"id": "t"}', **files})
    return mod


def test_a_brace_line_with_no_name_is_not_a_block():
    assert overrides.parse_top_blocks("{\n}\nfoo = {\n\ta = 1\n}\n") == {"foo": "foo = {\n\ta = 1\n}"}


def test_skipped_and_unreadable_mod_files_are_left_out(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "_CACHE", {"skip_dirs": ["wip"]})
    mod = _mod(tmp_path, {
        f"{CAT}/wip/w.txt": "REPLACE:skipped = {\n\tskip_key = skip_value\n}\n",
        f"{CAT}/good.txt": "REPLACE:good = {\n\tkey = value\n}\n"})
    (mod / CAT / "bad.txt").write_bytes(b"\xffREPLACE:bad = {\n\tbad_key = bad_value\n}\n")
    assert [o["block"] for o in overrides._find_overrides(mod)] == ["good"]
    assert set(overrides.mod_referenced_tokens(mod)) == {"key"}
    assert set(overrides.mod_referenced_values(mod)) == {"value"}
    assert overrides.mod_top_level_names(mod) == {"good"}


def _truncated_tar():
    """A tar whose one .txt member ends before its stated size."""
    buf, data = io.BytesIO(), b"x = 1\n" * 400
    with tarfile.open(fileobj=buf, mode="w") as tf:
        info = tarfile.TarInfo(f"{CAT}/x.txt")
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()[:700]


@pytest.mark.parametrize("raw", [b"", _truncated_tar()], ids=["empty", "broken"])
def test_a_failed_or_broken_archive_reads_nothing(tmp_path, monkeypatch, capsys, raw):
    monkeypatch.setattr(overrides, "_git_archive", lambda *a, **k: raw)
    repo = str(tmp_path / "no-repo")
    assert overrides.build_index(repo, "c", [CAT], "new") == {}
    assert overrides.build_vocab(repo, "c", "vocabulary") == {}
    assert overrides.vanilla_scalar_values(repo, "c", [CAT], {"x"}) == {}
    assert overrides.names_defined_in_vanilla(repo, "c", [CAT], {"x"}) == set()
    err = capsys.readouterr().err
    assert (" failed!" in err) if not raw else (" tar parse error!" in err and " tar error!" in err)


def test_nothing_is_read_for_no_names(tmp_path):
    assert overrides.vanilla_scalar_values(str(tmp_path), "c", [CAT], set()) == {}
    assert overrides.names_defined_in_vanilla(str(tmp_path), "c", [CAT], set()) == set()


def test_an_unresolvable_commit_has_no_cache_and_no_index(world):
    missing = "no-such-commit"
    assert overrides._block_cache_path(world.repo, missing, [CAT]) is None
    assert overrides.build_index_cached(world.repo, missing, [CAT]) == {}
    assert overrides.build_vocab(world.repo, missing) == {}


def test_a_corrupt_cache_is_read_again_and_an_unwritable_one_is_skipped(world, monkeypatch, tmp_path):
    blocks = overrides._block_cache_path(world.repo, world.new, [CAT])
    vocab = overrides._vocab_cache_path(world.repo, world.new)
    blocks.parent.mkdir(parents=True, exist_ok=True)
    blocks.write_text("{not json")
    vocab.write_text("{not json")
    assert (CAT, "some_building") in overrides.build_index_cached(world.repo, world.new, [CAT])
    assert overrides.build_vocab(world.repo, world.new)["upkeep"] == 1
    assert overrides.build_vocab(world.repo, world.new)["upkeep"] == 1      # now from the cache

    blocker = tmp_path / "blocker"
    blocker.write_text("a file where the cache folder should be")
    monkeypatch.setattr(overrides, "cache_path", lambda repo, name: blocker / name)
    assert (CAT, "some_building") in overrides.build_index_cached(world.repo, world.new, [CAT])
    assert overrides.build_vocab(world.repo, world.new)["upkeep"] == 1


def test_the_first_vanilla_file_that_defines_a_block_wins(tmp_path):
    tr = build_tracker(tmp_path, [("1.0", {f"{CAT}/a.txt": "dup = {\n\tx = 1\n}\n",
                                           f"{CAT}/b.txt": "dup = {\n\tx = 2\n}\n",
                                           f"{CAT}/notes.md": "dup = {\n\tx = 3\n}\n"})])
    vfile, text = overrides.build_index(tr.repo, tr.hashes["1.0"], [CAT])[(CAT, "dup")]
    assert vfile.endswith("a.txt") and "x = 1" in text


def test_a_name_assigned_anywhere_in_vanilla_counts_as_defined(tmp_path):
    tr = build_tracker(tmp_path, [("1.0", {f"{CAT}/a.txt": "outer = {\n\tnested = 1\n}\n",
                                           f"{CAT}/b.txt": "other = 1\n",
                                           f"{CAT}/notes.md": "listed = 1\n"})])
    h = tr.hashes["1.0"]
    assert overrides.names_defined_in_vanilla(tr.repo, h, [CAT], {"nested"}) == {"nested"}
    assert overrides.names_defined_in_vanilla(tr.repo, h, [CAT], {"nested", "listed"}) == {"nested"}


def test_scalar_values_read_only_single_values_of_the_wanted_names(tmp_path):
    cat = "in_game/common/script_values"
    tr = build_tracker(tmp_path, [("1.0", {f"{cat}/s.txt": "my_value = 5\nmy_block = { a = 1 }\n",
                                           f"{cat}/t.txt": "unrelated = 1\n"})])
    values = overrides.vanilla_scalar_values(tr.repo, tr.hashes["1.0"], [cat], {"my_value", "my_block"})
    assert list(values) == [(cat, "my_value")] and values[(cat, "my_value")][1] == "my_value = 5"


def test_an_override_block_whose_braces_never_close_is_unreadable(world):
    (world.mod / f"{CAT}/m.txt").write_text("REPLACE:some_building = {\n\tcost = 100\n")
    findings, out = _audit(world.mod, _tr(world), "1.0.0", "1.1.0")
    assert [f.kind for f in findings if f.name == "some_building"] == ["override_unreadable"]
    assert "## Unreadable REPLACE Blocks (1)" in out and "its braces never close" in out


def _tr(world):
    from types import SimpleNamespace
    return SimpleNamespace(repo=world.repo, hashes={"1.0.0": world.old, "1.1.0": world.new})


def test_a_mod_line_that_cannot_be_read_gives_no_block_and_no_value(tmp_path):
    mod = _mod(tmp_path, {"m.txt": "plain = 1\n"})
    assert overrides.extract_mod_block(mod, {"file": "missing.txt", "line": 1}) is None
    assert overrides.extract_mod_block(mod, {"file": "m.txt", "line": 9}) is None
    assert overrides.mod_scalar_text(mod, {"file": "missing.txt", "line": 1, "block": "plain"}) is None
    assert overrides.mod_scalar_text(mod, {"file": "m.txt", "line": 9, "block": "plain"}) is None
    assert overrides.mod_scalar_text(mod, {"file": "m.txt", "line": 1, "block": "plain"}) is None


def test_an_inject_overlap_needs_both_texts_and_a_block_with_keys(tmp_path):
    mod = _mod(tmp_path, {"m.txt": "INJECT:b = {\n}\nINJECT:c = {\n\tonly_mine = 1\n}\n"})
    assert overrides.inject_overlap(mod, {"file": "m.txt", "line": 3}, None, "c = {}") == ("unknown", [])
    assert overrides.inject_overlap(mod, {"file": "gone.txt", "line": 1}, "b = {}", "b = {}") == ("unknown", [])
    assert overrides.inject_overlap(mod, {"file": "m.txt", "line": 1}, "b = {}", "b = {\n\tx = 1\n}") \
        == ("unknown", [])
    assert overrides.inject_overlap(mod, {"file": "m.txt", "line": 3}, "c = {\n\ty = 1\n}",
                                    "c = {\n\ty = 2\n}") == ("ok", [])


def test_top_level_children_read_multi_line_children_after_a_late_brace():
    text = "x =\n{\n\ta = {\n\t\tb = 1\n\t}\n\tc = 2\n}"
    assert overrides._top_level_children(text) == {"a": "\ta = {\n\t\tb = 1\n\t}", "c": "\tc = 2"}


def test_the_deps_audit_stops_when_vanilla_vocabulary_cannot_be_read(world, monkeypatch):
    monkeypatch.setattr(VanillaBase, "vocab", lambda self, point, label="": {})
    with redirect_stdout(io.StringIO()), pytest.raises(SystemExit):
        overrides.run_deps_audit(world.mod, world.repo, "not-a-commit", "1.0.0 Test", world.new, "1.1.0 Test")


def test_a_deps_audit_with_no_version_names_prints_no_window_line(world):
    with redirect_stdout(io.StringIO()) as buf:
        overrides.run_deps_audit(world.mod, world.repo, world.old, "", world.new, "")
    assert buf.getvalue().splitlines()[1] == ""


def test_replace_targets_vanilla_defines_only_nested_or_not_at_all(tmp_path):
    bt = f"{CAT}/b.txt"
    snap = {bt: "outer = {\n\tnested_thing = { a = 1 }\n}\n"}
    tr = build_tracker(tmp_path, [("1.0", snap), ("1.1", snap)])
    mod = _mod(tmp_path, {f"{CAT}/m.txt": "REPLACE:nested_thing = {\n\ta = 2\n}\n"
                                          "REPLACE:ghost = {\n\ta = 1\n}\n"})
    findings, out = _audit(mod, tr, "1.0", "1.1")
    assert sorted((f.kind, f.name) for f in findings) == [("override_absent", "ghost"),
                                                         ("override_nonblock", "nested_thing")]
    assert "## Not Found in Vanilla (1)" in out
    assert "## Defined in Vanilla, but Not as a Top-Level Block (1)" in out


def test_single_value_replaces_of_a_removed_or_missing_value(tmp_path):
    sv = "in_game/common/script_values/v.txt"
    tr = build_tracker(tmp_path, [("1.0", {sv: "gone_value = 1\n"}), ("1.1", {sv: "other = 2\n"})])
    mod = _mod(tmp_path, {"in_game/common/script_values/m.txt":
                          "REPLACE:gone_value = 2\nREPLACE:ghost_value = 3\n"})
    findings, _out = _audit(mod, tr, "1.0", "1.1")
    assert sorted((f.kind, f.name) for f in findings) == [("override_absent", "ghost_value"),
                                                         ("override_orphaned", "gone_value")]


def test_a_copy_that_cannot_be_read_shadows_nothing(tmp_path):
    mod = _mod(tmp_path, {})
    (mod / CAT).mkdir(parents=True)
    (mod / CAT / "v.txt").write_bytes(b"\xffb = {}\n")
    ov = {"type": "REPLACE", "category": CAT, "block": "b", "file": f"{CAT}/m.txt", "line": 1}
    assert overrides.shadowed_targets(mod, [ov], {(CAT, "b"): (f"{CAT}/v.txt", "b = {}")}) == []


def test_the_inject_report_shows_new_removed_long_and_diffed_changes(tmp_path):
    mod = _mod(tmp_path, {"m.txt": "INJECT:t = {\n\tmine = 1\n}\n"})
    ov = {"type": "INJECT", "block": "t", "file": "m.txt", "line": 1}
    long_new = "t = {\n" + "".join(f"\tk{i} = {i}\n" for i in range(12)) + "}"
    with redirect_stdout(io.StringIO()) as buf:
        overrides.print_inject_section([(ov, None, ("v.txt", "t = {\n\ta = 1\n}")),
                                        (ov, ("v.txt", "t = {\n\ta = 1\n}"), None),
                                        (ov, ("v.txt", "t = {\n}"), ("v.txt", long_new))], False, mod)
        overrides.print_inject_section([(ov, ("v.txt", "t = {\n\ta = 1\n}"), ("v.txt", "t = {\n\ta = 2\n}")),
                                        (ov, ("v.txt", "t = {}"), ("v.txt", "t = {}"))], True, mod)
    out = buf.getvalue()
    assert "*(new block, did not exist at the baseline)*" in out and "*(removed from vanilla)*" in out
    assert "... and 2 more lines" in out
    assert out.count("```diff") == 1 and "+\ta = 2" in out


def test_an_inject_block_marks_only_the_keys_vanilla_changed(tmp_path):
    mod = _mod(tmp_path, {"m.txt": "INJECT:t = {\n\ta = 1\n\tb = 1\n}\n"})
    ov = {"type": "INJECT", "block": "t", "file": "m.txt", "line": 1}
    f = Finding("override_inject_overlap", "t", "m.txt:1", "", None, {"target": "override:x/t"}, "1.1")
    block = overrides.inject_block(mod, ov, [("a", "\ta = 0", "\ta = 2")], f, "v.txt", "t = {\n\ta = 2\n}")
    assert [r["first"] for r in block["changes"]] == [2]
    assert [p["key"] for p in block["pairs"]] == ["a"]


def test_a_repeated_override_is_audited_once(world):
    _write_tree(world.mod, {f"{CAT}/n.txt": "REPLACE:some_building = {\n\tcost = 100\n\tlegacy_mod = 1\n}\n"})
    _findings, out = _audit(world.mod, _tr(world), "1.0.0", "1.1.0")
    assert "**2** unique overrides scanned" in out


def test_an_inject_in_a_generated_file_is_left_to_its_tool(world):
    (world.mod / f"{CAT}/m.txt").write_text("# AUTO-GENERATED\nINJECT:some_building = {\n\tx = 1\n}\n")
    findings, _out = _audit(world.mod, _tr(world), "1.0.0", "1.1.0")
    assert [f.kind for f in findings if f.name == "some_building" or "m.txt" in str(f.location)] \
        == ["override_generated"]


def test_an_inject_collision_without_a_run_context_dates_from_the_new_version(world):
    (world.mod / f"{CAT}/m.txt").write_text("INJECT:some_building = {\n\tupkeep = 9\n}\n")
    findings, _out = _audit(world.mod, _tr(world), "1.0.0", "1.1.0", ctx=False)
    hit = [f for f in findings if f.kind == "override_inject_overlap"]
    assert len(hit) == 1 and hit[0].since == "1.1.0"
