"""The audits read each DLC file of the tracker at the module path the game loads
it at (dlc/D009_x/in_game/... is read as in_game/...)."""
import io
import tarfile
from contextlib import redirect_stdout

from conftest import _write_tree, audit_args, build_tracker, make_ctx
from pdxaudit import tracker
from pdxaudit.overrides import run_override_audit

BASE = "in_game/common/building_types/b.txt"
DLC = "dlc/D009_x/in_game/common/building_types/d009.txt"
MANIFEST = "dlc/D009_x/checksum_manifest.txt"


def _tracker(tmp_path):
    return build_tracker(tmp_path, [("1.0", {BASE: "base_building = {\n\tcost = 1\n}\n",
                                             DLC: "dlc_building = {\n\tcost = 2\n}\n",
                                             MANIFEST: "abc\n"})])


def test_game_path_strips_the_dlc_folder():
    assert tracker.game_path(DLC) == "in_game/common/building_types/d009.txt"
    assert tracker.game_path(BASE) == BASE
    assert tracker.game_path(MANIFEST) is None


def test_tree_files_lists_dlc_files_at_their_module_path_after_the_base_game(tmp_path):
    tr = _tracker(tmp_path)
    paths = [p for p, _b in tracker.tree_files(tr.repo, tr.hashes["1.0"])
             if p.startswith("in_game/common")]
    assert paths == [BASE, "in_game/common/building_types/d009.txt"]


def test_an_archive_of_a_module_folder_holds_its_dlc_copies(tmp_path):
    tr = _tracker(tmp_path)
    for spec in (["in_game/common/building_types"], ["*.txt"]):
        raw = tracker._git_archive(tr.repo, tr.hashes["1.0"], spec)
        with tarfile.open(fileobj=io.BytesIO(raw)) as tf:
            names = {m.name for m in tf.getmembers() if m.isfile() and m.name.endswith(".txt")}
        assert names == {BASE, "in_game/common/building_types/d009.txt"}


def test_an_inject_into_a_dlc_definition_finds_it_in_vanilla(tmp_path):
    tr = _tracker(tmp_path)
    mod = tmp_path / "mod"
    _write_tree(mod, {".metadata/metadata.json": '{"id": "t"}',
                      "in_game/common/building_types/m.txt": "INJECT:dlc_building = {\n\tcost = 5\n}\n"})
    with redirect_stdout(io.StringIO()):
        findings = run_override_audit(mod, tr.repo, tr.hashes["1.0"], "1.0 Test", tr.hashes["1.0"],
                                      "1.0 Test", audit_args(), make_ctx(tr.repo, "1.0"))
    assert not any(f.kind == "override_absent" for f in findings)


def test_a_dlc_inject_does_not_make_its_type_a_merging_type(tmp_path):
    from pdxaudit import dupes
    reforms = "in_game/common/government_reforms"
    tr = build_tracker(tmp_path, [("1.0", {f"{reforms}/base.txt": "my_reform = {\n}\n",
                                           f"dlc/D009_x/{reforms}/d009.txt": "INJECT:my_reform = {\n}\n"})])
    data = dupes.vanilla_definitions(tr.repo, tr.hashes["1.0"])
    assert "common/government_reforms" not in dupes.merge_types(data)
    assert data["files"][f"{reforms}/d009.txt"] == ["my_reform"]
