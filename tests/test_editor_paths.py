"""Editor and word-diff paths that the main tests do not reach: the WSL path of a
Windows program, starting the editor detached, and whitespace-only differences."""
import types

from pdxaudit import editor
from pdxaudit.worddiff import word_spans


def test_a_windows_path_comes_from_wslpath_or_stays_as_it_is(monkeypatch):
    monkeypatch.setattr(editor.subprocess, "run", lambda *a, **k: types.SimpleNamespace(
        returncode=0, stdout="C:\\mods\\a.txt\n"))
    assert editor._windows_path("/mnt/c/mods/a.txt") == "C:\\mods\\a.txt"
    monkeypatch.setattr(editor.subprocess, "run", lambda *a, **k: types.SimpleNamespace(returncode=1, stdout=""))
    assert editor._windows_path("/home/a.txt") == "/home/a.txt"


def test_the_editor_starts_in_its_own_session(monkeypatch):
    seen = {}
    monkeypatch.setattr(editor.subprocess, "Popen", lambda argv, **kw: seen.update(argv=argv, **kw))
    editor.launch(["code", "-g", "a.txt:3"])
    assert seen["argv"] == ["code", "-g", "a.txt:3"] and seen["start_new_session"] is True


def test_whitespace_alone_is_no_word_difference():
    assert word_spans("a b", "a  b") == ([], [])
