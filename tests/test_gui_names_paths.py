"""GUI-name paths that the main tests do not reach: odd binding text, raw blocks,
the names cache on a bad disk, an engine database that does not open, and runs
with no names, no run context, or no vanilla GUI at the new version."""
import io
from contextlib import redirect_stdout

from conftest import _write_tree, build_tracker
from pdxaudit import gui_names
from pdxaudit.base import VanillaBase
from pdxaudit.tracker import cache_key, cache_path

GUI = "in_game/gui/a.gui"


def test_binding_text_with_stray_brackets_numbers_scopes_and_an_open_quote():
    assert gui_names.binding_names("a] [$x] [12.5] [y 'abc") == {"y"}


def test_a_raw_block_and_a_type_with_no_parent_define_only_the_type():
    text = "inverted_switch = { a = 1 }\ntypes T {\n\ttype foo = {\n\t}\n}\n"
    assert gui_names.file_names(text) == {"defs": {("type", "foo")}, "uses": [], "bindings": []}


def test_the_names_cache_survives_a_bad_file_and_a_bad_disk(tmp_path):
    tr = build_tracker(tmp_path, [("1.0", {GUI: "template t {\n}\n"})])
    h, base = tr.hashes["1.0"], VanillaBase(tr.repo)
    cache = cache_path(tr.repo, f"guinames-v{gui_names.NAMES_CACHE_VERSION}-{cache_key(tr.repo, h)}.json")
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text("{not json")
    assert gui_names.build_vanilla_gui_names(base, h)["template"] == {"t"}
    gui_names._write_cache(None, {"a": 1})
    blocker = tmp_path / "blocker"
    blocker.write_text("a file where the cache folder should be")
    gui_names._write_cache(blocker / "x.json", {"a": 1})
    assert blocker.is_file()




def test_an_engine_database_that_does_not_open_is_reported(tmp_path, capsys):
    bad = tmp_path / "syntax.db"
    bad.write_text("not a database")
    assert gui_names.engine_names(str(bad)) is None
    assert "could not read the engine data" in capsys.readouterr().err


def _run(mod, tr, old, ctx=None):
    with redirect_stdout(io.StringIO()):
        return gui_names.run_gui_names_audit(mod, tr.repo, old, "1.0 Test", tr.hashes["1.1"], "1.1 Test",
                                             ctx, engine=False)


def test_a_mod_with_no_gui_names_has_no_findings(tmp_path):
    tr = build_tracker(tmp_path, [("1.0", {GUI: "template t {\n}\n"}), ("1.1", {GUI: "template t {\n}\n"})])
    mod = tmp_path / "mod"
    _write_tree(mod, {".metadata/metadata.json": '{"id": "t"}'})
    assert _run(mod, tr, tr.hashes["1.0"]) == []


def test_without_a_run_context_an_unknown_old_version_reads_every_version(tmp_path):
    tr = build_tracker(tmp_path, [("1.0", {GUI: "template gone_t {\n}\n"}), ("1.1", {GUI: "template t {\n}\n"})])
    mod = tmp_path / "mod"
    _write_tree(mod, {".metadata/metadata.json": '{"id": "t"}',
                      "in_game/gui/m.gui": 'w = {\n\tusing = gone_t\n\ttext = "[NeverExisted.Thing]"\n}\n'})
    assert [(f.kind, f.name) for f in _run(mod, tr, "not-a-version")] == [("deps_gui_dropped", "gone_t")]


def test_no_vanilla_gui_at_the_new_version_stops_the_check(tmp_path, capsys):
    tr = build_tracker(tmp_path, [("1.0", {GUI: "template t {\n}\n"}),
                                  ("1.1", {"in_game/common/a.txt": "a = 1\n"})])
    mod = tmp_path / "mod"
    _write_tree(mod, {".metadata/metadata.json": '{"id": "t"}', "in_game/gui/m.gui": "w = { using = t }\n"})
    assert _run(mod, tr, tr.hashes["1.0"]) == []
    assert "Could not read the GUI names of vanilla" in capsys.readouterr().err
