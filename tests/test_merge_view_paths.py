"""Merge page paths that the main tests do not reach: no versions, a plan that
fails, files to merge by hand, the sort orders, choices with no file, saved choices,
the dialog of your own text, and builds that fail."""
import copy
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from test_merge_view import M_TXT, _settle, window  # noqa: E402,F401


def test_no_versions_plan_nothing_and_a_failed_plan_says_so(window, monkeypatch):
    page = window.merge_page
    monkeypatch.setattr(page, "old_tag", lambda: "")
    page.plan_all()
    assert window.merge_calls == []
    monkeypatch.undo()
    failed = []
    monkeypatch.setattr(window, "_start", lambda argv, on_done, text, command=None: on_done(1))
    monkeypatch.setattr(window, "_job_failed", failed.append)
    page.plan_all()
    assert page.plan is None and failed == ["The merge plan stopped with an error. Its output is in the Log."]


def test_a_file_to_merge_by_hand_says_why_and_cannot_be_applied(window):
    page = window.merge_page
    page.plan_all()
    f = page.file(M_TXT)
    f.update(stale_entries=["entry:e"], format={"failed": True}, not_set=[["it has no choice", 2]],
             choices={"all": "take"})
    f["removed_check"]["passed"] = False
    page.select_file(M_TXT)
    note = page.file_note.text()
    for part in ("does not apply to 2 decisions", "It has no choice (2).", "no vanilla change explains",
                 "entry is out of date", "pdx-format did not accept"):
        assert part in note
    assert page._state(f) == "hand"
    assert page._apply_block("nope") == "Pick a file."
    f["open"] = 0
    assert page._apply_block(M_TXT) == "The merge cannot write this file. Merge it by hand."
    calls = len(window.merge_calls)
    page.apply_file(M_TXT)
    assert len(window.merge_calls) == calls


def test_the_sort_orders_and_a_file_with_no_work_left(window):
    page = window.merge_page
    page.plan_all()
    idle = dict(copy.deepcopy(page.file(M_TXT)), file="in_game/common/z/idle.txt", diff="", open=0,
                stale_entries=[], format={})
    idle["removed_check"]["passed"] = True
    page.plan["files"].append(idle)
    for sort in ("most", "fewest"):
        page.sort_combo.setCurrentIndex(page.sort_combo.findData(sort))
        page._show_plan()
        assert M_TXT in page.file_names() and idle["file"] not in page.file_names()


def test_choices_with_no_file_on_the_page_do_nothing(window):
    page = window.merge_page
    page.plan_all()
    page.select_file(None)
    page.choose_all("take")
    page.clear_choices()
    page.edit_text({})
    page._set_own({}, [0, 1], "x")
    page._mark({"address": {"identity": "x", "path": []}}, "take")
    page.rebuild("nope")
    assert page.choices == {}


def test_saved_choices_skip_a_page_without_a_store_and_report_a_disk_error(window, monkeypatch):
    page = window.merge_page
    page.plan_all()
    said = []
    monkeypatch.setattr(window, "_status", said.append)

    def boom(*a):
        raise OSError("disk full")
    monkeypatch.setattr("pdxaudit.merge_cli.save_choices", boom)
    page._save()
    assert said == ["Could not save your choices: disk full"]
    monkeypatch.setattr(window, "store", None)
    page._save()
    assert len(said) == 1


def test_clear_saved_asks_first(window, monkeypatch):
    page = window.merge_page
    page.plan_all()
    page.clear_saved()                         # no choices: nothing to ask
    page.select_file(M_TXT)
    page.choose_all("keep")
    _settle(window)
    answers = iter([QtWidgets.QMessageBox.StandardButton.No, QtWidgets.QMessageBox.StandardButton.Yes])
    monkeypatch.setattr(QtWidgets.QMessageBox, "question", lambda *a, **k: next(answers))
    page.clear_saved()
    assert page.choices
    page.clear_saved()
    _settle(window)
    assert page.choices == {}


def test_the_dialog_of_your_own_text_saves_or_warns(window, monkeypatch):
    page = window.merge_page
    page.plan_all()
    page.select_file(M_TXT)
    d = next(d for d in page.decisions() if d["kind"] == "vanilla_added")
    block = page.own_block(d)
    warned, texts = [], iter(["REPLACE:x = {", None])

    def run(dlg):
        edit = dlg.findChild(QtWidgets.QPlainTextEdit)
        for b in dlg.findChildren(QtWidgets.QPushButton):
            if b.text() == "Start from mine":
                b.click()
        text = next(texts)
        if text is not None:
            edit.setPlainText(text)
        next(b for b in dlg.findChildren(QtWidgets.QPushButton) if b.text() == "Save").click()
        return 0
    monkeypatch.setattr(QtWidgets.QDialog, "exec", run)
    monkeypatch.setattr(QtWidgets.QMessageBox, "warning", lambda *a: warned.append(a[2]))
    page._own_dialog(d, block)
    assert warned == ["Your custom merge cannot go in: your text leaves 1 block open."]
    page._own_dialog(d, block)
    _settle(window)
    assert any(o["text"] for o in page.choices[M_TXT]["own"])


def test_the_dialog_of_a_block_with_your_text_can_remove_it_and_a_bad_block_cannot_save(window, monkeypatch):
    page = window.merge_page
    page.plan_all()
    page.select_file(M_TXT)
    d = next(d for d in page.decisions() if d["kind"] == "vanilla_added")
    block = page.own_block(d)
    removed, saves = [], []
    monkeypatch.setattr(page, "remove_own", lambda d, b: removed.append(b))

    def run(dlg):
        buttons = {b.text(): b for b in dlg.findChildren(QtWidgets.QPushButton)}
        saves.append(buttons["Save"].isEnabled())
        if "Remove Custom Merge" in buttons:
            buttons["Remove Custom Merge"].click()
        return 0
    monkeypatch.setattr(QtWidgets.QDialog, "exec", run)
    page._own_dialog(d, dict(block, own="REPLACE:x = {}\n"))
    page._own_dialog(d, dict(block, problem="it overlaps"))
    assert removed and saves == [True, False]


def test_a_build_that_fails_says_so_and_a_view_error_clears_the_view(window, monkeypatch):
    page = window.merge_page
    page.plan_all()
    page.select_file(M_TXT)
    said = []
    monkeypatch.setattr(window, "_status", said.append)
    monkeypatch.setattr(window, "_in_background", lambda name, work, done, failed: failed())
    page.rebuild(M_TXT)
    assert said == [f"Could not update {M_TXT}. The error is in the Log."] and M_TXT not in page.building
    page._view_done(("error", None))
    page._view_done(({}, ("none", None, None)))
    assert page.view_text() == ""


def _first(page, kind="vanilla_added"):
    return next(d for d in page.decisions() if d["kind"] == kind)


def test_a_click_in_a_row_selects_it(window):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    page = window.merge_page
    page.plan_all()
    page.select_file(M_TXT)
    rows = page.row_widgets()
    target = next(r for r in rows if r is not page._selected)
    press = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(1, 1), QPointF(1, 1), Qt.MouseButton.LeftButton,
                        Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    label = target.findChild(QtWidgets.QLabel)
    assert page.eventFilter(label, press) is False and page._selected is target


def test_buttons_wait_while_a_command_runs(window, monkeypatch):
    page = window.merge_page
    page.plan_all()
    monkeypatch.setattr(window, "busy_reason", "Wait for the audit.", raising=False)
    window.process = object()
    try:
        page.select_file(M_TXT)
        page._refresh_file(M_TXT)
        assert page._row_buttons and not any(b.isEnabled() for b in page._row_buttons)
    finally:
        window.process = None


def test_a_button_that_no_choice_can_use_says_why(window):
    from pdxaudit import merge_cli
    page = window.merge_page
    page.plan_all()
    page.select_file(M_TXT)
    assert page._blocked({"action": "open"}, "take") == "No choice applies to this change. Merge it by hand."
    d = _first(page)
    page._gathered[merge_cli.choice_key(d)] = {"keep": ["open", None, "first; the node moved"]}
    assert page._blocked(d, "keep") == "The node moved."
    page.building.add(M_TXT)
    page._gathered.pop(merge_cli.choice_key(d))
    assert page._shown_action(d) == d["action"]
    page._show_updating(M_TXT)
    assert "Updating the file" in page.file_note.text()
    page.building.discard(M_TXT)


def test_a_choice_that_does_not_apply_is_named_on_its_row(window):
    from pdxaudit import merge_cli
    page = window.merge_page
    page.plan_all()
    page.select_file(M_TXT)
    d = _first(page)
    rec = page._record(page.file(M_TXT))
    rec["nodes"][merge_cli.choice_key(d)] = "take"
    d["action"] = "open"
    row = dict((id(x), r) for x, r in page._rows)[id(d)]
    page._fill_row(row, d)
    assert "Your choice Accept Vanilla Change does not apply" in row.what.text()


def test_a_new_plan_of_a_file_redraws_its_rows_or_leaves_the_page(window, monkeypatch):
    page = window.merge_page
    page.plan_all()
    page.select_file(M_TXT)
    page._refresh_file("in_game/other.txt")            # another file: the rows stay
    f = page.file(M_TXT)
    f["decisions"] = f["decisions"][1:]
    page._refresh_file(M_TXT)
    assert len(page.row_widgets()) == len(f["decisions"])
    page.plan["files"] = [x for x in page.plan["files"] if x is not f]
    page._refresh_file(M_TXT)
    assert page.row_widgets() == []
    page.plan = None
    page._refresh_file(M_TXT)
    page.apply_ready()


def test_a_build_for_a_plan_that_changed_meanwhile_is_dropped(window, monkeypatch):
    page = window.merge_page
    page.plan_all()
    page.select_file(M_TXT)
    old = page.file(M_TXT)

    def background(name, work, done, failed):
        if name.startswith("merge build"):
            page.plan = dict(page.plan, files=[dict(x) for x in page.plan["files"]])
            done(None)
    monkeypatch.setattr(window, "_in_background", background)
    page.rebuild(M_TXT)
    assert page.file(M_TXT) is not old and page.file(M_TXT)["merged"] == old["merged"]


def test_edit_text_finds_the_block_in_the_background(window, monkeypatch):
    page = window.merge_page
    page.plan_all()
    page.select_file(M_TXT)
    seen = []
    monkeypatch.setattr(window, "_in_background", lambda name, work, done, failed: seen.append(name))
    page.edit_text(_first(page))
    assert seen == ["merge own text"]


def test_a_refused_write_stays_on_the_list(window, monkeypatch):
    page = window.merge_page
    page.plan_all()
    said = []
    monkeypatch.setattr(window, "_status", said.append)
    page._after_apply([M_TXT])
    assert M_TXT in page.file_names() and said == ["Wrote 0 files; 1 refused, see the Log."]


def test_saved_choices_need_a_store(window, monkeypatch):
    page = window.merge_page
    monkeypatch.setattr(window, "store", None)
    page._versions_of_choices = None
    page._load_saved()
    assert page._versions_of_choices is None
