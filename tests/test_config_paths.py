"""Config paths that the main tests do not reach: a file that is JSON but not an
object, tracker and game folders that need a note or are refused, values that are
already set, keys --unset cannot remove, and the view of list settings."""
import json
import types

import pytest

import pdxaudit.config as config


@pytest.fixture
def cfg_files(tmp_path, monkeypatch):
    for key in ("PDX_VANILLA_REPO", "PDX_GAME_ROOT", "PDX_PATCH_NAME"):
        monkeypatch.delenv(key, raising=False)
    data, former = tmp_path / "data.json", tmp_path / "former.json"
    monkeypatch.setattr(config, "writable_path", lambda: data)
    monkeypatch.setattr(config, "_former_paths", lambda: [former])
    config.invalidate()
    yield types.SimpleNamespace(data=data, former=former)
    config.invalidate()


def test_a_config_file_that_is_not_an_object_is_ignored_and_not_written(cfg_files, capsys):
    cfg_files.data.write_text("[1, 2]", encoding="utf-8")
    assert config.load_config() == {}
    assert "is not a JSON object" in capsys.readouterr().err
    with pytest.raises(config.ConfigError, match="is not a JSON object"):
        config.set_value("patch_name", "Pavia")


def test_a_tracker_path_that_is_a_file_is_refused_and_an_empty_folder_is_noted(cfg_files, tmp_path):
    (tmp_path / "file.git").write_text("")
    with pytest.raises(config.ConfigError, match="is a file, not a folder"):
        config.set_value("vanilla_repo", str(tmp_path / "file.git"))
    (tmp_path / "empty.git").mkdir()
    assert any("is empty" in m for m in config.set_value("vanilla_repo", str(tmp_path / "empty.git")))


def test_a_game_folder_without_in_game_is_noted(cfg_files, tmp_path):
    (tmp_path / "game").mkdir()
    assert any("has no in_game/ directory" in m for m in config.set_value("game_root", str(tmp_path / "game")))


def test_a_blank_patch_name_is_refused():
    with pytest.raises(config.ConfigError, match="cannot be empty"):
        config._check_patch_name(" \t")


def test_setting_the_same_value_again_says_so(cfg_files):
    config.set_value("patch_name", "Pavia")
    assert config.set_value("patch_name", "Pavia")[0].startswith("patch_name is already Pavia in ")


def test_unset_refuses_a_key_it_cannot_remove(cfg_files):
    with pytest.raises(config.ConfigError, match="not a setting --unset can remove"):
        config.unset_value("skip_dirs")


def test_the_view_lists_list_settings_and_the_left_over_file(cfg_files):
    cfg_files.former.write_text(json.dumps({"skip_dirs": ["a", "b"]}), encoding="utf-8")
    view = config.config_view()
    view["settings"].append(dict(view["settings"][0], key="skip_dirs", shown=["a", "b"]))
    view["settings"].append(dict(view["settings"][0], key="skip_files", shown=[]))
    out = config.render_config(view)
    assert "- `skip_dirs`: a, b" in out and "- `skip_files`: (none)" in out
    assert "is left over from an earlier version" in out
