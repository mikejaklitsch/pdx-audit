"""Same-path file audit paths that the main tests do not reach: split edge cases,
line changes across missing versions, files too large to compare line by line,
unreadable and binary copies, and the limits of --block."""
import io
import types
from contextlib import redirect_stdout

from conftest import _write_tree, audit_args, build_tracker, make_ctx
from pdxaudit import files as file_audit
from pdxaudit.base import VanillaBase

EV = "in_game/events/flavor.txt"
CSV = "in_game/map_data/adjacencies.csv"
META = {".metadata/metadata.json": '{"id": "t"}'}


def _run(tr, mod, args=None, ctx=True):
    tags = list(tr.hashes)
    old, new = tags[0], tags[-1]
    with redirect_stdout(io.StringIO()) as buf:
        found = file_audit.run_file_audit(mod, tr.repo, tr.hashes[old], f"{old} Test", tr.hashes[new],
                                          f"{new} Test", args or audit_args(),
                                          make_ctx(tr.repo, new) if ctx else None)
    return found, buf.getvalue()


def _mod(tmp_path, files):
    mod = tmp_path / "mod"
    _write_tree(mod, dict(META, **files))
    return mod


def test_a_comment_after_a_string_is_cut():
    assert file_audit._code('a = "x # y" # note') == 'a = "     " '


def test_a_dangling_assignment_and_an_unclosed_block_are_still_items():
    items = file_audit._split("a =\nb = 1\nd = {\n\te = 1\n")
    assert [(i[0], i[3]) for i in items] == [("(top level)", "a ="), ("(top level)", "b = 1"),
                                             ("d", "d = { e = 1")]
    [last] = file_audit._split("x = 1\nc =\n")[1:]
    assert last[3] == "c =" and last[2] == len("x = 1\nc =\n")


def test_a_label_the_newest_version_lacks_is_neither_added_nor_kept():
    assert file_audit.added_at("x", [{"x"}, None]) is None
    assert file_audit.added_at("x", [{"x"}, {"y"}]) is None
    assert file_audit.removed_at("x", [{"y"}, {"x"}]) is None


def test_line_changes_with_no_version_and_with_a_missing_version():
    assert file_audit.line_changes("a", [None, None]) == (None, [])
    b, found = file_audit.line_changes("a\nb\nc\nd", ["a\nb\nc\nd", None, "a\nb\nc\nd2"])
    assert b == 0 and [(c["kind"], c["since"]) for c in found] == [("vanilla_changed", 2)]


def test_line_changes_skip_a_hunk_the_copy_took_and_date_a_kept_deletion_at_the_newest():
    b, found = file_audit.line_changes("a2\nb\nc\nd", ["a\nb\nc\nd", "a2\nb\nc\nd2"])
    assert b == 0 and [(c["kind"], c["vanilla"]) for c in found] == [("vanilla_changed", "d2")]
    b, found = file_audit.line_changes("x\ny\nx", ["x\ny\nx", "x\ny"])
    assert [(c["kind"], c["since"]) for c in found] == [("vanilla_removed", 1)]


def test_bulk_change_names_the_closest_version_and_the_first_change():
    assert file_audit.bulk_change("a\nb", [None, "a\nb", "a\nc"]) == {
        "base": 1, "since": 2, "lines": 2,
        "vanilla": file_audit.hashlib.sha1(b"a\nc").hexdigest()}
    assert file_audit.bulk_change("a", ["a", None]) is None
    assert file_audit.bulk_change("a", ["a", "a"]) is None


def test_a_file_that_cannot_be_read_defines_nothing(tmp_path):
    (tmp_path / "bad.txt").write_bytes(b"\xffa = { }\n")
    assert file_audit._names(tmp_path / "bad.txt") == set()


def test_files_too_large_to_compare_line_by_line_are_bulk_changes(tmp_path, monkeypatch):
    monkeypatch.setattr(file_audit, "LINES_MAX", 2)
    csv1, csv2 = "a;b\nc;d\ne;f\n", "a;b\nc;D\ne;f\n"
    ev1 = "ev.1 = {\n\ta = 1\n\tb = 1\n}\nev.2 = {\n\ta = 1\n\tb = 1\n}\n"
    ev2 = "ev.1 = {\n\ta = 2\n\tb = 1\n}\nev.2 = {\n\ta = 1\n\tb = 1\n}\n"
    tr = build_tracker(tmp_path, [("1.0", {CSV: csv1, EV: ev1}), ("1.1", {CSV: csv2, EV: ev2})])
    mod = _mod(tmp_path, {CSV: csv1, EV: ev1.replace("\tb = 1\n}\nev.2", "\tb = 1\n\n}\nev.2")})
    found, out = _run(tr, mod)
    assert sorted((f.kind, f.name, f.since, f.base) for f in found) == [
        ("file_bulk_changed", "ev.1", "1.1", "1.0"), ("file_bulk_changed", CSV, "1.1", "1.0")]
    assert out.count("too large to compare statement by statement") == 2


def test_a_text_file_copy_vanilla_never_changed_is_current(tmp_path):
    tr = build_tracker(tmp_path, [("1.0", {CSV: "a;b\n", EV: "x = 1\n"}), ("1.1", {CSV: "a;b\n", EV: "x = 2\n"})])
    mod = _mod(tmp_path, {CSV: "a;b\n"})
    assert _run(tr, mod)[0] == []


def test_a_copy_whose_vanilla_versions_cannot_be_read_is_not_audited(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(VanillaBase, "blobs", lambda self, ids: {})
    tr = build_tracker(tmp_path, [("1.0", {EV: "ev.1 = { a = 1 }\n"}), ("1.1", {EV: "ev.1 = { a = 2 }\n"})])
    mod = _mod(tmp_path, {EV: "ev.1 = { a = 1 }\n"})
    assert _run(tr, mod)[0] == []
    assert "could not read 2 tracked version(s) of" in capsys.readouterr().err


def test_a_binary_copy_is_listed_as_not_audited(tmp_path):
    tr = build_tracker(tmp_path, [("1.0", {EV: "ev.1 = { a = 1 }\n"}), ("1.1", {EV: "ev.1 = { a = 2 }\n"})])
    mod = _mod(tmp_path, {})
    (mod / EV).parent.mkdir(parents=True)
    (mod / EV).write_bytes(b"ev.1\0binary")
    found, _out = _run(tr, mod)
    assert [(f.kind, f.name) for f in found] == [("file_untracked", EV)]


def test_block_leaves_out_removed_files_and_text_files(tmp_path):
    other = "in_game/events/old.txt"
    tr = build_tracker(tmp_path, [("1.0", {EV: "ev.1 = { a = 1 }\n", other: "ev.9 = { }\n", CSV: "a;b\n"}),
                                  ("1.1", {EV: "ev.1 = { a = 2 }\n", CSV: "a;c\n"})])
    mod = _mod(tmp_path, {EV: "ev.1 = { a = 1 }\nev.0 = { }\n", other: "ev.9 = { }\n", CSV: "a;b\n"})
    found, _out = _run(tr, mod, args=audit_args(block="ev.1"))
    assert [(f.kind, f.name) for f in found] == [("file_vanilla_changed_mid", "ev.1")]


def test_block_keeps_a_definition_vanilla_deleted_out_of_the_report(tmp_path):
    tr = build_tracker(tmp_path, [("1.0", {EV: "ev.1 = { a = 1 }\nev.2 = { }\n"}),
                                  ("1.1", {EV: "ev.1 = { a = 1 }\n"})])
    mod = _mod(tmp_path, {EV: "ev.1 = { a = 1 }\nev.2 = { }\n"})
    assert _run(tr, mod, args=audit_args(block="ev.2"))[0] == []


def test_a_large_definition_with_no_inner_block_is_compared_whole(tmp_path, monkeypatch):
    monkeypatch.setattr(file_audit, "SPLIT_LINES", 1)
    v1, v2 = "a = 1\nb = 1\n", "a = 1\nb = 2\n"
    tr = build_tracker(tmp_path, [("1.0", {EV: v1}), ("1.1", {EV: v2})])
    mod = _mod(tmp_path, {EV: v1})
    found, _out = _run(tr, mod)
    assert [(f.kind, f.name) for f in found] == [("file_bulk_changed", "(top level)")]


def test_an_installed_file_that_cannot_be_read_is_listed_as_unknown(tmp_path, monkeypatch):
    game = tmp_path / "game"
    _write_tree(game, {"in_game/map_data/default.map": "provinces = x\n"})
    monkeypatch.setenv("PDX_GAME_ROOT", str(game))
    tr = build_tracker(tmp_path, [("1.0", {"x.txt": ""}), ("1.1", {"x.txt": ""})])
    mod = _mod(tmp_path, {"in_game/map_data/default.map": "provinces = y\n"})
    real = file_audit.Path.read_bytes

    def read_bytes(self):
        if self == game / "in_game/map_data/default.map":
            raise OSError("locked")
        return real(self)
    monkeypatch.setattr(file_audit.Path, "read_bytes", read_bytes)
    found, _out = _run(tr, mod, ctx=False)
    assert [(f.kind, f.detail) for f in found] == [("file_untracked", file_audit._UNTRACKED[None])]
