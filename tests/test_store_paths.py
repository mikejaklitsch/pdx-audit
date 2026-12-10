"""Record store paths that the main tests do not reach: other operating systems,
unreadable records, failed writes, and the edge cases of orphan removal."""
import json
import subprocess
import types

import pytest

from pdxaudit import store as st


@pytest.fixture
def data_home(tmp_path, monkeypatch):
    home = tmp_path / "xdg"
    monkeypatch.setenv("XDG_DATA_HOME", str(home))
    monkeypatch.setattr(st.sys, "platform", "linux")
    for k, v in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@e"),
                 ("GIT_COMMITTER_NAME", "t"), ("GIT_COMMITTER_EMAIL", "t@e")):
        monkeypatch.setenv(k, v)
    return home


def _mod(tmp_path, git=False):
    mod = tmp_path / "mod"
    (mod / ".metadata").mkdir(parents=True)
    (mod / ".metadata/metadata.json").write_text(json.dumps({"id": "testmod"}), encoding="utf-8")
    if git:
        for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "first"]):
            subprocess.run(["git", "-C", str(mod), *args], check=True, capture_output=True)
    return mod


def test_the_data_folder_on_windows_and_macos(monkeypatch, tmp_path):
    monkeypatch.setattr(st.sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    assert st.data_root() == tmp_path / "local" / "pdx-audit"
    monkeypatch.setattr(st.sys, "platform", "darwin")
    monkeypatch.setattr(st.Path, "home", lambda: tmp_path / "home")
    assert st.data_root() == tmp_path / "home/Library/Application Support/pdx-audit"


def test_git_that_cannot_start_answers_nothing(monkeypatch, tmp_path):
    def missing(*a, **k):
        raise OSError("no git")
    monkeypatch.setattr(st.subprocess, "run", missing)
    assert st._git(tmp_path, "status") is None


def test_an_unreadable_record_is_never_overwritten(data_home, tmp_path, capsys):
    mod = _mod(tmp_path)
    record = data_home / "pdx-audit/testmod/record.json"
    record.parent.mkdir(parents=True)
    record.write_text("{broken", encoding="utf-8")
    s = st.Store(mod, "testmod")
    s.state["dismissed"]["x"] = {}
    assert s.save() is False
    assert record.read_text(encoding="utf-8") == "{broken"
    assert "record not saved" in capsys.readouterr().err


def test_a_record_of_the_wrong_shape_reads_as_empty(data_home, tmp_path):
    mod = _mod(tmp_path)
    record = data_home / "pdx-audit/testmod/record.json"
    record.parent.mkdir(parents=True)
    record.write_text("[1, 2]", encoding="utf-8")
    assert st.Store(mod, "testmod").state == st.empty_state()
    record.write_text(json.dumps({"dismissed": "not a table"}), encoding="utf-8")
    assert st.Store(mod, "testmod").state == st.empty_state()


def test_a_failed_write_removes_its_temp_file_when_it_can(data_home, tmp_path, monkeypatch):
    s = st.Store(_mod(tmp_path), "testmod")
    s.state["dismissed"]["x"] = {}

    def fail(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(st.os, "replace", fail)
    with pytest.raises(OSError):
        s.save()
    assert list(s.dir.glob(".*tmp*")) == []
    monkeypatch.setattr(st, "remove_file", fail)
    with pytest.raises(OSError):
        s.save()
    assert len(list(s.dir.glob(".*tmp*"))) == 1


def test_a_git_mod_without_records_has_no_orphans(data_home, tmp_path, capsys):
    s = st.Store(_mod(tmp_path, git=True), "testmod")
    assert s.orphans() == []
    assert st.remove_orphaned_records(s, force=True) == 0
    assert "No orphaned pdx-audit records for testmod." in capsys.readouterr().out


def test_a_mod_without_an_id_has_no_store(tmp_path):
    (tmp_path / "mod").mkdir()
    store, why = st.open_store(tmp_path / "mod")
    assert store is None and why


def _with_orphan(data_home, tmp_path):
    s = st.Store(_mod(tmp_path, git=True), "testmod")
    s.state["dismissed"]["x"] = {}
    s.save()
    orphan = s.commits_dir / ("f" * 40 + ".json")
    orphan.write_text("{}")
    return st.Store(s.mod_root, "testmod"), orphan


def test_closing_the_prompt_aborts_the_removal(data_home, tmp_path, monkeypatch, capsys):
    s, orphan = _with_orphan(data_home, tmp_path)
    monkeypatch.setattr(st.sys, "stdin", types.SimpleNamespace(isatty=lambda: True))

    def closed(*_a):
        raise EOFError
    monkeypatch.setattr("builtins.input", closed)
    assert st.remove_orphaned_records(s) == 0
    assert orphan.exists() and "Aborted." in capsys.readouterr().out


def test_a_record_whose_commit_returns_or_cannot_be_removed_is_kept(data_home, tmp_path, monkeypatch, capsys):
    s, orphan = _with_orphan(data_home, tmp_path)
    monkeypatch.setattr(st.Store, "reachable", lambda self: {"f" * 40})
    monkeypatch.setattr(st.Store, "orphans", lambda self: ["f" * 40])
    st.remove_orphaned_records(s, force=True)
    assert orphan.exists() and "its commit is now on a branch" in capsys.readouterr().out

    def refuse(*a, **k):
        raise OSError("in use")
    monkeypatch.setattr(st.Store, "reachable", lambda self: set())
    monkeypatch.setattr(st, "remove_file", refuse)
    st.remove_orphaned_records(s, force=True)
    assert orphan.exists() and "in use" in capsys.readouterr().err
