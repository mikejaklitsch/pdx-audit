"""Change-report paths that the main tests do not reach: vanilla's statement added
first in a REPLACE's block, and --diff under a changed REPLACE."""
import io
import types
from contextlib import redirect_stdout

from conftest import _write_tree, audit_args, build_tracker, make_ctx
from pdxaudit.files import run_file_audit
from pdxaudit.overrides import run_override_audit

CAT = "in_game/common/building_types"


def _audit(mod, tr, **kw):
    args = types.SimpleNamespace(**vars(audit_args(**kw)), results_file="r.json")
    with redirect_stdout(io.StringIO()) as buf:
        found = run_override_audit(mod, tr.repo, tr.hashes["1.0"], "1.0 Test", tr.hashes["1.1"], "1.1 Test",
                                   args, make_ctx(tr.repo, "1.1"))
    return found, buf.getvalue()


def _setup(tmp_path):
    tr = build_tracker(tmp_path, [("1.0", {f"{CAT}/b.txt": "b = {\n\tx = 1\n}\n"}),
                                  ("1.1", {f"{CAT}/b.txt": "b = {\n\tnew = 1\n\tx = 1\n}\n"})])
    mod = tmp_path / "mod"
    _write_tree(mod, {".metadata/metadata.json": '{"id": "t"}', f"{CAT}/m.txt": "REPLACE:b = {\n\tx = 1\n}\n"})
    return tr, mod


def test_vanillas_statement_added_first_in_a_file_anchors_above_its_first_line(tmp_path):
    ev = "in_game/events/flavor.txt"
    tr = build_tracker(tmp_path, [("1.0", {ev: "namespace = ev\n"}), ("1.1", {ev: "first = 1\nnamespace = ev\n"})])
    mod = tmp_path / "mod"
    _write_tree(mod, {".metadata/metadata.json": '{"id": "t"}', ev: "namespace = ev\n"})
    args = types.SimpleNamespace(**vars(audit_args()), results_file="r.json")
    with redirect_stdout(io.StringIO()):
        [f] = run_file_audit(mod, tr.repo, tr.hashes["1.0"], "1.0 Test", tr.hashes["1.1"], "1.1 Test",
                             args, make_ctx(tr.repo, "1.1"))
    [row] = f.data["changes"]
    assert row["anchor"] == 0 and row["vanilla"] == "first = 1"


def test_diff_shows_vanillas_change_since_the_copys_version(tmp_path):
    tr, mod = _setup(tmp_path)
    _found, out = _audit(mod, tr, diff=True)
    assert "```diff" in out and "+\tnew = 1" in out
