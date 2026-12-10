"""Command line paths that the main tests do not reach: the subcommand hand-off,
colour, a mod without an id, trackers with too few commits, and refs that are not
on the tracked history."""
import os
import subprocess

import pytest

from conftest import _write_tree
from pdxaudit import cli as cli_module

from test_cli import cli  # noqa: F401  (fixture)


def _bare(path):
    subprocess.run(["git", "init", "--bare", "-q", str(path)], check=True)
    return str(path)


def test_the_intent_and_merge_subcommands_hand_off(monkeypatch):
    import pdxaudit.intent_cli
    import pdxaudit.merge_cli
    monkeypatch.setattr(pdxaudit.intent_cli, "main", lambda argv: 3)
    monkeypatch.setattr(pdxaudit.merge_cli, "main", lambda argv: 4)
    for sub, code in (("intent", 3), ("merge", 4)):
        monkeypatch.setattr(cli_module.sys, "argv", ["pdx-audit", sub, "x"])
        with pytest.raises(SystemExit) as e:
            cli_module.main()
        assert e.value.code == code


def test_clearing_an_empty_cache_says_so(cli):
    code, out, _err = cli("--clear-cache")
    assert code == 0 and "has no cache files." in out


def test_display_opens_the_app(cli, monkeypatch):
    import pdxaudit.app
    seen = {}
    monkeypatch.setattr(pdxaudit.app, "launch", lambda mod, repo, opts: seen.update(opts) or 0)
    code, _out, _err = cli("--display", "--overrides")
    assert code == 0 and seen["audits"] == ["overrides"] and seen["missing_tracker"] is None


def test_color_always_renders_the_report(cli):
    code, out, _err = cli("--overrides", "--color", "always")
    assert code == 0 and "\033[" in out


def test_a_mod_without_an_id_runs_without_records(cli, tmp_path):
    mod = tmp_path / "noid"
    _write_tree(mod, {".metadata/metadata.json": '{"name": "No Id"}'})
    code, _out, err = cli("--overrides", mod=mod)
    assert code == 0 and "findings records are disabled for this run" in err
    code, _out, err = cli("--show-dismissed", mod=mod)
    assert code == 1 and err.startswith("Error: ")


def test_undismissing_an_unknown_id_is_an_error(cli):
    code, _out, err = cli("--undismiss", "abcdef12")
    assert code == 1 and err.startswith("Error: ")


def test_a_tracker_with_no_commits_or_one_commit_cannot_be_audited(cli, tmp_path, world):
    empty = _bare(tmp_path / "empty.git")
    code, _out, err = cli("--vanilla-repo", empty)
    assert code == 1 and "No commits in vanilla-tracker." in err
    one = tmp_path / "one.git"
    subprocess.run(["git", "clone", "-q", "--bare", "--single-branch", "--depth", "1",
                    f"file://{world.repo}", str(one)], check=True, capture_output=True)
    code, _out, err = cli("--vanilla-repo", str(one))
    assert code == 1 and "Need at least 2 commits in vanilla-tracker." in err


def test_list_commits_names_each_version(cli):
    code, out, _err = cli("--list-commits")
    assert code == 0 and out.startswith("Available vanilla-tracker commits:") and len(out.splitlines()) == 3


def test_a_commit_off_the_tracked_history_is_refused(cli, world):
    tree = subprocess.run(["git", "--git-dir", world.repo, "rev-parse", f"{world.new}^{{tree}}"],
                          capture_output=True, text=True, check=True).stdout.strip()
    stray = subprocess.run(["git", "--git-dir", world.repo, "commit-tree", tree, "-m", "stray"],
                           capture_output=True, text=True, check=True,
                           env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@e",
                                    GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@e")).stdout.strip()
    code, _out, err = cli("--old", stray)
    assert code == 1 and f"Error: --old '{stray}' is not a tracked commit." in err


def test_full_compares_from_the_oldest_version(cli):
    code, out, _err = cli("--overrides", "--full")
    assert code == 0 and "1.0.0 → 1.1.0" in out
