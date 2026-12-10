"""Tracker paths that the main tests do not reach: missing repositories and
caches, failed git calls, and the errors --commit stops on."""
import subprocess
import types

import pytest

import pdxaudit.config as config
from conftest import _write_tree
from pdxaudit import tracker
from pdxaudit.tracker import SnapshotError


@pytest.fixture
def git_identity(monkeypatch):
    for k, v in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@e"),
                 ("GIT_COMMITTER_NAME", "t"), ("GIT_COMMITTER_EMAIL", "t@e")):
        monkeypatch.setenv(k, v)


def _bare(path):
    subprocess.run(["git", "init", "--bare", "-q", str(path)], check=True)
    return path


def _game(tmp_path):
    game = tmp_path / "game"
    _write_tree(game, {"in_game/common/a.txt": "a = 1\n"})
    return game


def test_a_vanilla_repo_given_on_the_command_line_must_exist(tmp_path):
    repo, why = tracker.locate_vanilla_repo(tmp_path, str(tmp_path / "nowhere"))
    assert repo is None and why.startswith("Vanilla repo not found at ")


def test_an_empty_tracker_has_no_commits(tmp_path):
    assert tracker.get_commits(str(_bare(tmp_path / "empty.git"))) == []


def test_a_corrupt_tree_listing_is_read_again_and_an_unwritable_one_is_skipped(world, monkeypatch, tmp_path):
    path = tracker.cache_path(world.repo, f"tree-v2-{tracker.cache_key(world.repo, world.new)}.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json")
    files = tracker.tree_files(world.repo, world.new)
    assert any(p.endswith("in_game/gui/vanilla.gui") for p, _blob in files)
    blocker = tmp_path / "blocker"
    blocker.write_text("a file where the cache folder should be")
    monkeypatch.setattr(tracker, "cache_path", lambda repo, name: blocker / name)
    assert tracker.tree_files(world.repo, world.new) == files
    assert tracker.tree_files(world.repo, "no-such-commit") == []


def test_cat_file_reads_nothing_when_git_fails_and_skips_missing_ids(world, monkeypatch):
    blob = dict(tracker.tree_files(world.repo, world.new))
    some = next(iter(blob.values()))
    assert set(tracker._cat_file(world.repo, ["f" * 40, some], 30)) == {some}

    def timeout(*a, **k):
        raise subprocess.TimeoutExpired("git", 1)
    monkeypatch.setattr(tracker.subprocess, "run", timeout)
    assert tracker._cat_file(world.repo, [some], 30) == {}
    monkeypatch.setattr(tracker.subprocess, "run", lambda *a, **k: types.SimpleNamespace(stdout=b""))
    assert tracker._cat_file(world.repo, [some], 30) == {}


def test_prune_cache_keeps_everything_for_an_empty_tracker_and_other_files(tmp_path):
    repo = str(_bare(tmp_path / "empty.git"))
    d = tracker.cache_dir_of(repo)
    d.mkdir(parents=True)
    kept = d / f"vocab-v1-{'0' * 40}.json"
    kept.write_text("{}")
    tracker.prune_cache(repo)
    assert kept.exists()


def test_cache_files_that_cannot_be_removed_are_left(world, monkeypatch):
    d = tracker.cache_dir_of(world.repo)
    d.mkdir(parents=True, exist_ok=True)
    stale = d / f"vocab-v1-{'0' * 40}.json"
    stale.write_text("{}")
    (d / "notes.json").write_text("{}")

    def refuse(*a, **k):
        raise OSError("in use")
    monkeypatch.setattr(tracker, "remove_file", refuse)
    tracker.prune_cache(world.repo)
    assert tracker.clear_cache(world.repo) == (0, 0)
    assert stale.exists()


def test_clear_cache_without_a_cache_folder_deletes_nothing(tmp_path):
    assert tracker.clear_cache(str(tmp_path / "repo.git")) == (0, 0)


def test_a_ref_git_resolves_outside_the_list_has_no_name(world):
    assert tracker.resolve_ref(world.repo, world.new, [], "new") == ""


def test_an_unknown_ref_suggests_the_versions_it_starts(world, capsys):
    commits = tracker.get_commits(world.repo)
    with pytest.raises(SystemExit):
        tracker.resolve_ref(world.repo, "1.1", commits, "new")
    assert "did you mean: 1.1.0?" in capsys.readouterr().err


def test_a_stale_check_skips_game_files_it_cannot_read(world, monkeypatch, tmp_path):
    game = tmp_path / "game"
    (game / "in_game/gui/vanilla.gui").mkdir(parents=True)     # a folder, not the file
    monkeypatch.setenv("PDX_GAME_ROOT", str(game))
    assert tracker.warn_if_tracker_stale(world.repo, world.new) is None


def test_the_tracker_path_comes_from_the_environment_or_beside_the_mod(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "_CACHE", {})
    monkeypatch.setenv("PDX_VANILLA_REPO", str(tmp_path / "t.git"))
    assert tracker.resolve_tracker_path(None, None).name == "t.git"
    monkeypatch.delenv("PDX_VANILLA_REPO")
    mod = tmp_path / "mods" / "m"
    _write_tree(mod, {".metadata/metadata.json": "{}"})
    assert tracker.resolve_tracker_path(str(mod), None) == mod.parent.resolve() / "vanilla-tracker" / "repo.git"


def test_hashing_no_files_and_a_short_answer_from_git(tmp_path, monkeypatch):
    repo = _bare(tmp_path / "r.git")
    assert tracker.hash_files(repo, []) == []
    monkeypatch.setattr(tracker.subprocess, "run", lambda *a, **k: types.SimpleNamespace(stdout=""))
    with pytest.raises(SnapshotError):
        tracker.hash_files(repo, [tmp_path / "a.txt"])


def test_a_snapshot_removes_a_stale_index_and_checks_the_hash_count(tmp_path):
    repo = _bare(tmp_path / "r.git")
    (repo / tracker.SNAPSHOT_INDEX_NAME).write_text("left by a crashed run")
    assert tracker.snapshot_tree(repo, tmp_path, []) == "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
    assert not (repo / tracker.SNAPSHOT_INDEX_NAME).exists()
    with pytest.raises(SnapshotError):
        tracker.snapshot_tree(repo, tmp_path, [tmp_path / "a.txt"], hashes=[])


def test_a_failed_repack_and_stat_write_only_warn(tmp_path, capsys):
    tracker.pack_loose_objects(tmp_path / "not-a-repo")
    tracker._save_commit_stat(tmp_path / "missing" / "repo.git", tmp_path, "t", 0, {})
    err = capsys.readouterr().err
    assert "Warning: git repack failed" in err and "Warning: could not write" in err


def test_commit_stops_without_a_game_folder(tmp_path, capsys):
    with pytest.raises(SystemExit):
        tracker.do_commit(tmp_path / "repo.git", "1.0", "Test", str(tmp_path / "no-game"))
    assert "Error: game directory not found" in capsys.readouterr().err


def test_commit_stops_on_a_tag_it_already_has(tmp_path, git_identity, capsys):
    repo, game = tmp_path / "repo.git", _game(tmp_path)
    tracker.do_commit(repo, "1.0", "Test", str(game))
    with pytest.raises(SystemExit):
        tracker.do_commit(repo, "1.0", "Test", str(game))
    assert "Error: tag '1.0' already exists in the tracker." in capsys.readouterr().err


def test_commit_stops_when_git_does_not_hash_every_file(tmp_path, git_identity, monkeypatch, capsys):
    def short(*a, **k):
        raise SnapshotError("short")
    monkeypatch.setattr(tracker, "commit_hashes", short)
    with pytest.raises(SystemExit):
        tracker.do_commit(tmp_path / "repo.git", "1.0", "Test", str(_game(tmp_path)))
    assert "git did not hash every game file; nothing committed." in capsys.readouterr().err
