"""App window paths that the main tests do not reach: background work that fails,
the command slot, runs that stop, warnings and banners, the summary line, the
version label, browse dialogs, and the tracker's commits."""
import os
import types

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from test_app import _findings, _payload, _settle, window  # noqa: E402,F401


def test_background_work_that_fails_is_logged_and_calls_its_fallback(window):
    failed = []
    window._in_background("thing", lambda: 1 / 0, lambda r: None, lambda: failed.append(1))
    _settle(window)
    assert failed == [1] and "Could not read the thing: division by zero" in window.log.toPlainText()


def test_the_command_slot_takes_one_command_and_a_start_failure_ends_it(window):
    from PySide6.QtCore import QProcess
    done = []
    busy = types.SimpleNamespace(kill=lambda: done.append("kill"), deleteLater=lambda: None,
                                 waitForFinished=lambda ms: None)
    window.process = busy
    window._start(["--x"], done.append, "text")
    assert window.process is busy
    window.stop_job()
    window._failed_to_start(QProcess.ProcessError.FailedToStart, done.append)
    assert window.process is None and done == ["kill", 1]
    assert f"Could not start" in window.log.toPlainText()
    window._finished(0, done.append)
    assert done == ["kill", 1]


def test_a_command_with_a_subcommand_runs_it(window, monkeypatch):
    from PySide6.QtCore import QProcess
    started = []
    monkeypatch.setattr(QProcess, "start", lambda self, exe, args: started.append(args))
    window._start(["--dry-run"], lambda code: None, "Planning", command="merge")
    assert started[0][:3] == ["-m", "pdxaudit.cli", "merge"]
    window.process = None
    window._set_busy(False)


def test_a_run_that_stops_shows_the_log_and_a_banner(window):
    window.last_line = "Error: boom"
    window._run_done(1)
    assert window.pages.currentIndex() == 3 and window.output_stack.currentIndex() == 1
    assert window.run_banners[0][1] == "The run stopped: Error: boom"
    _settle(window)


def test_without_a_tracker_a_run_opens_the_settings(window):
    window.vanilla_repo = ""
    window.start_run()
    assert window.pages.currentIndex() == 4


def test_a_run_writes_its_results_to_the_store(window, monkeypatch):
    started = []
    monkeypatch.setattr(window, "_start", lambda argv, on_done, text, command=None: started.append(argv))
    window.start_run()
    assert started and started[0][-2] == "--results-file"


def test_warnings_become_banners_and_the_summary_counts_the_rest(window):
    payload = _payload(_findings())
    payload.update(warnings=["Vanilla tracker OUT OF DATE", "Something else"], info=2, dismissed=1)
    window.show_results(payload)
    _settle(window)
    texts = [t for _tone, t, _b, _a in window.run_banners]
    assert texts[0].startswith("The game has changed") and texts[1] == "Something else"
    assert "2 informational" in window.extra_label.text() and "1 dismissed" in window.extra_label.text()
    window.run_banners[0][3]()
    assert window.pages.currentIndex() == 2
    window.show_results(dict(payload, records=[], warnings=[]))
    _settle(window)
    assert window.counts_label.text().startswith("No action needed")


def test_no_results_show_no_change_note_and_orphans_get_a_banner(window):
    window.payload = None
    window.check_for_changes()
    assert not window.changed_label.isVisible()
    window._show_store_views(([], [{"commit": "abc"}]))
    window._render_banners()
    _settle(window)
    labels = [w.text() for w in window.findChildren(QtWidgets.QLabel) if "findings record(s)" in w.text()]
    assert labels


def test_dismissed_findings_are_listed_and_a_waiter_runs(window):
    ran = []
    window._store_waiters.append(lambda: ran.append(1))
    entry = {"id": "1", "name": "n", "label": "l", "detail": "d", "gone": True, "on": "1.0", "reason": "r",
             "fid": "f"}
    window._show_store_views(([entry], []))
    item = window.dismissed_tree.topLevelItem(0)
    assert item.text(3) == "d · no longer found in the last run" and ran == [1]
    window.refresh_store_views(then=lambda: ran.append(2))
    _settle(window)
    assert ran == [1, 2]


def test_the_version_label_names_the_full_window_or_the_chosen_old_version(window):
    window.full_box.setChecked(True)
    window._update_window_label()
    oldest = window.commits[-1][1]
    assert window.window_button.text().startswith(oldest)
    window.full_box.setChecked(False)
    window.old_combo.setCurrentIndex(window.old_combo.findData(window.commits[-1][0]))
    window._update_window_label()
    assert window.window_button.text().startswith(oldest)


def test_a_tracker_that_cannot_be_read_has_no_commits(window, monkeypatch):
    from pdxaudit import app as appmod

    def boom(repo):
        raise RuntimeError("bad repo")
    monkeypatch.setattr(appmod, "get_commits", boom)
    window.load_commits()
    assert window.commits == []


def test_browse_fills_a_setting_and_cancel_leaves_it(window, monkeypatch, tmp_path):
    saved = []
    monkeypatch.setattr(window, "save_setting", saved.append)
    answers = iter([str(tmp_path), ""])
    monkeypatch.setattr(QtWidgets.QFileDialog, "getExistingDirectory", lambda *a: next(answers))
    window._browse_setting("game_root")
    window._browse_setting("game_root")
    assert saved == ["game_root"] and window.setting_edits["game_root"].text() == str(tmp_path)


def _shown(window):
    window.show_results(_payload(_findings()))
    _settle(window)
    return {r["name"]: r for r in window.listed_records()}


def test_dismiss_records_the_finding_or_says_why_not(window, monkeypatch):
    from pdxaudit import results
    records = _shown(window)
    window.select_record(records["some_building"])
    _settle(window)
    warned = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "warning", lambda *a: warned.append(a[2]))
    real = results.dismiss
    monkeypatch.setattr(results, "dismiss", lambda *a: ([], ["the record is locked"]))
    window.dismiss_current()
    assert warned == ["the record is locked"]
    monkeypatch.setattr(results, "dismiss", real)
    window.reason_edit.setText("kept on purpose")
    window.dismiss_current()
    _settle(window)
    assert window.status_msg.text().startswith("Dismissed ") and window.payload["dismissed"] == 1
    assert "some_building" not in {r["name"] for r in window.listed_records()}


def test_restore_needs_a_selection_and_reports_errors(window, monkeypatch):
    from pdxaudit import app as appmod, results
    window.restore_selected()
    assert window.status_msg.text() == "Select the dismissed findings to restore."
    item = QtWidgets.QTreeWidgetItem(["1"])
    item.setData(0, appmod.ROLE, "fid")
    window.dismissed_tree.addTopLevelItem(item)
    item.setSelected(True)
    warned = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "warning", lambda *a: warned.append(a[2]))
    monkeypatch.setattr(results, "undismiss", lambda root, ids: (ids, ["one was gone"]))
    window.restore_selected()
    assert warned == ["one was gone"] and window.status_msg.text().startswith("Restored 1 finding(s).")
    _settle(window)


def test_open_file_uses_the_system_or_the_editor_and_says_when_neither_works(window, monkeypatch, world):
    from pdxaudit import app as appmod
    window.open_file("no/such/file.txt", 1)
    rel = "in_game/common/building_types/m.txt"
    monkeypatch.setattr(appmod.config, "setting", lambda key: ("", None))
    monkeypatch.setattr(appmod.QDesktopServices, "openUrl", lambda url: False)
    window.open_file(rel, 1)
    assert window.status_msg.text() == "No program opens m.txt. Set an editor command on the Settings page."
    monkeypatch.setattr(appmod.config, "setting", lambda key: ("ed {file}:{line}", "config"))

    def boom(cmd):
        raise OSError("no such program")
    monkeypatch.setattr(appmod.editor, "launch", boom)
    warned = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "warning", lambda *a: warned.append(a[2]))
    window.open_file(rel, 1)
    assert warned and "no such program" in warned[0]


def test_commit_needs_a_version_and_passes_the_patch_and_the_game_folder(window, monkeypatch, tmp_path):
    started = []
    monkeypatch.setattr(window, "_start", lambda argv, on_done, text, command=None: started.append(argv))
    window.commit_version()
    assert window.status_msg.text().startswith("Enter the game version")
    window.snap_version.setText("1.2.0")
    window.snap_patch.setText("Patch")
    monkeypatch.setattr(QtWidgets.QFileDialog, "getExistingDirectory", lambda *a: str(tmp_path))
    window._browse_game_root()
    window.commit_version()
    assert started == [["--commit", "1.2.0", "--patch-name", "Patch", "--game-root", str(tmp_path)]]


def test_a_commit_that_ends_reloads_the_tracker_and_reports(window, monkeypatch):
    reloaded = []
    window.last_line = "Committed 1.2.0"
    window._commit_done(0)
    assert window.status_msg.text() == "Committed 1.2.0"
    monkeypatch.setattr(window, "reload_tracker", lambda: reloaded.append(1))
    window.vanilla_repo = ""
    window._commit_done(1)
    assert reloaded == [1] and window.status_msg.text() == "The commit was not made: Committed 1.2.0"


def test_orphan_removal_asks_first_and_reports_the_outcome(window, monkeypatch):
    started = []
    monkeypatch.setattr(window, "_start", lambda argv, on_done, text, command=None: started.append(argv))
    window.orphans = []
    window._confirm_orphan_removal()
    assert window.status_msg.text() == "No orphaned records."
    window.orphans = ["/x/rec.json"]
    answers = iter([QtWidgets.QMessageBox.StandardButton.No, QtWidgets.QMessageBox.StandardButton.Yes])
    monkeypatch.setattr(QtWidgets.QMessageBox, "question", lambda *a: next(answers))
    window._confirm_orphan_removal()
    window._confirm_orphan_removal()
    assert started == [["--remove-orphaned-records", "--force"]]
    window.remove_orphans()
    window.last_line = ""
    window._orphans_done(0)
    assert window.status_msg.text() == "Orphaned records removed."
    window._orphans_done(1)
    window._clear_cache_done(1)
    assert window.status_msg.text().startswith("The cache was not cleared")
    window.vanilla_repo = ""
    window.clear_cache()
    assert "no cache to clear" in window.settings_message.text()
    _settle(window)


def test_loc_values_and_info_texts(window):
    loc = {"audit": "loc", "since": "1.1", "yours": None}
    assert window._value_pair(dict(loc, key={"change": "removed", "old": "a"}))[0].endswith("defined)")
    assert "added" in window._value_pair(dict(loc, key={"change": "added", "new": "b"}))[1]
    assert window._value_pair(dict(loc, key={"mod": "m", "old": "a", "new": "b"}))[0] == '"m"'
    html = window._info_html({"audit": "dupes", "detail": "a.txt:1; b.txt:2", "data": {"vanilla_file": "v.txt"}})
    assert "Defined at" in html and "b.txt:2" in html and "v.txt" in html
    assert "plain" in window._info_html({"audit": "loc", "detail": "plain"})


def test_a_folder_row_opens_and_shows_its_count_and_toggles_redraw_the_finding(window):
    from pdxaudit import app as appmod
    records = _shown(window)
    window.select_record(records["some_building"])
    for toggle in (window._side_by_side_toggled, window._flatten_toggled, window._expand_sources_toggled):
        toggle(True)
    _settle(window)
    assert window.current["name"] == "some_building"

    def walk(item):
        for i in range(item.childCount()):
            yield item.child(i)
            yield from walk(item.child(i))
    folder = next(it for it in walk(window.tree.invisibleRootItem())
                  if (it.data(0, appmod.ROLE) or {}).get("type") in ("folder", "file"))
    was = folder.isExpanded()
    window._toggle_item(folder)
    assert folder.isExpanded() is not was
    window._show_item(folder)
    assert window.sentence_label.text().endswith("findings")


def test_the_wslg_socket_is_used_when_the_runtime_folder_lacks_it(monkeypatch, tmp_path):
    import pathlib
    from pdxaudit import app as appmod
    (tmp_path / "wslg").mkdir()
    (tmp_path / "wslg" / "wayland-0").write_text("")
    monkeypatch.setattr(appmod, "Path", lambda p: pathlib.Path(str(p).replace("/mnt/wslg/runtime-dir",
                                                                                   str(tmp_path / "wslg"))))
    monkeypatch.setattr(appmod.sys, "platform", "linux")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    monkeypatch.delenv("QT_QPA_PLATFORM")
    appmod._use_wslg_wayland_socket()
    assert os.environ["QT_QPA_PLATFORM"] == "wayland" and os.environ["XDG_RUNTIME_DIR"] == str(tmp_path / "wslg")


def test_launch_opens_the_window_and_runs_the_app(monkeypatch):
    from pdxaudit import app as appmod
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    palette, style = app.palette(), app.style().name()
    shown = []
    monkeypatch.setattr(appmod, "MainWindow", lambda *a: types.SimpleNamespace(
        resize=lambda w, h: None, show=lambda: shown.append(a)))
    monkeypatch.setattr(QtWidgets.QApplication, "exec", lambda *a: 0)
    try:
        assert appmod.launch("mod", "repo", {}) == 0 and shown == [("mod", "repo", {})]
    finally:
        app.setPalette(palette)
        app.setStyle(style)


def _press(widget, x, y, kind=None):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    kind = kind or QEvent.Type.MouseButtonPress
    return QMouseEvent(kind, QPointF(x, y), QPointF(x, y), Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                       Qt.KeyboardModifier.NoModifier)


def _block_view():
    from pdxaudit.app import BlockView
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    view = BlockView()
    view.resize(600, 300)
    rows = [{"text": f"a{i} = 1", "n": i} for i in range(1, 40)]
    rows.append({"text": "b = 2", "n": 40, "mark": "stale", "sign": "+", "emph": [(0, 1)], "note": "vanilla added it"})
    rows.append({"toggle": "definition · a.txt:1", "open": True, "rows": [{"text": "c = 1", "n": 1}]})
    view.set_rows(rows, [("Defined at", ["a.txt:1"])], None)
    return view


def test_the_block_view_paints_each_kind_of_row_and_opens_folds_and_toggles():
    view = _block_view()
    view.set_wrap(True)
    assert not view.grab().isNull()
    folds = [(top, row) for top, _h, row in view.items if "fold" in row]
    toggles = [(top, row) for top, _h, row in view.items if "toggle" in row]
    assert folds and toggles
    bar = view.verticalScrollBar()
    for top, row in (toggles[0], folds[0]):
        bar.setValue(int(top))
        view.mousePressEvent(_press(view, 5, top - bar.value() + 2))
    assert toggles[0][1]["open"] is False
    assert not any("fold" in row for _t, _h, row in view.items)
    view.mousePressEvent(_press(view, 5, 1))         # a click on no fold or toggle
    view.grab()


def test_the_overlay_scroll_bar_shows_on_hover_and_drags_or_pages():
    from PySide6.QtCore import QEvent
    view = _block_view()
    view.show()
    view.resize(600, 90)
    QtWidgets.QApplication.instance().processEvents()
    sb = view.vscroll
    sb.enterEvent(None)
    assert sb.hovered
    thumb = sb._thumb()
    sb.mousePressEvent(_press(sb, 2, thumb.top() + 1))
    assert sb.dragging
    sb.mouseMoveEvent(_press(sb, 2, thumb.top() + 40, QEvent.Type.MouseMove))
    assert view.verticalScrollBar().value() > 0
    sb.mouseReleaseEvent(_press(sb, 2, thumb.top() + 40, QEvent.Type.MouseButtonRelease))
    assert not sb.dragging
    sb.mouseMoveEvent(_press(sb, 2, 5, QEvent.Type.MouseMove))          # no drag: nothing moves
    at = view.verticalScrollBar().value()
    sb.mousePressEvent(_press(sb, 2, sb.height() - 1))
    assert view.verticalScrollBar().value() > at
    sb.leaveEvent(None)
    assert not sb.hovered
    sb.grab()
    view.clear()
    assert sb._thumb() is None
    sb.mousePressEvent(_press(sb, 2, 2))
    sb.grab()
    view.close()


def test_the_window_paints_its_list_its_bars_and_its_popups(window):
    records = _shown(window)
    window.resize(1200, 800)
    window.show()
    window.select_record(records["some_building"])
    _settle(window)
    app = QtWidgets.QApplication.instance()
    app.processEvents()
    assert not window.grab().isNull()
    window.tree.viewport().grab()
    window.sev_bar.grab()
    window._open_window_popup()
    app.processEvents()
    assert window.window_popup.isVisible()
    window.window_popup.hide()
    window.close()


def test_the_files_view_paints_full_paths_whole_or_cut_at_the_left(window):
    _shown(window)
    window.set_list_mode("files")
    window.resize(1200, 800)
    window.show()
    app = QtWidgets.QApplication.instance()
    app.processEvents()
    window.tree.viewport().grab()
    window.tree.setFixedWidth(120)
    app.processEvents()
    assert not window.tree.viewport().grab().isNull()
    window.close()


def test_actions_without_a_finding_a_selection_or_a_command_do_nothing(window, monkeypatch):
    from pdxaudit import results
    for toggle in (window._side_by_side_toggled, window._flatten_toggled, window._expand_sources_toggled):
        toggle(False)
    window.current = None
    window.dismiss_current()
    window.open_in_editor()
    window.stop_job()
    window._pick_editor(0)
    window._settings_note("")
    assert not window.settings_message.isVisible()
    monkeypatch.setattr(QtWidgets.QFileDialog, "getExistingDirectory", lambda *a: "")
    window._browse_game_root()
    assert window.snap_game.text() == ""
    item = QtWidgets.QTreeWidgetItem(["1"])
    window.dismissed_tree.addTopLevelItem(item)
    item.setSelected(True)
    monkeypatch.setattr(results, "undismiss", lambda root, ids: ([], []))
    window.restore_selected()
    _settle(window)
    assert window._vanilla_html("plain").endswith("plain</span>")


def test_output_with_no_lines_and_after_the_command_ended_only_goes_to_the_log(window):
    from PySide6.QtCore import QProcess
    window.log_fresh = False
    window._read(b"done\n")
    window._read(b"\n")
    assert window.log.toPlainText().endswith("done\n\n") and window.status_msg.text() != "done"
    window._failed_to_start(QProcess.ProcessError.Crashed, lambda code: None)
    window._in_background("thing", lambda: 1 / 0, lambda r: None)
    _settle(window)
    assert "Could not read the thing" in window.log.toPlainText()


def test_closing_the_window_stops_its_command_and_settings_wait_for_it(window):
    killed = []
    window.process = types.SimpleNamespace(kill=lambda: killed.append(1), waitForFinished=lambda ms: None)
    try:
        window._open_page(4)
        window.close()
    finally:
        window.process = None
    assert killed == [1]


def test_the_settings_object_is_the_apps_own():
    from pdxaudit import app as appmod
    assert appmod._settings().applicationName() == "pdx-audit"
