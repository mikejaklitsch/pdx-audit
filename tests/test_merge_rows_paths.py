"""Merge-row helpers on paths the app tests do not reach: lines past the end,
decisions whose node or block no text holds, a span with no short block around
it, and files the worker no longer holds."""
from pdxaudit import merge_rows


def test_locate_falls_back_to_the_copy_and_block_of_needs_a_place():
    text = "REPLACE:x = {\n\ta = 1\n}\n"
    assert merge_rows.locate({"line": 9, "copy": "x", "path": [{"key": "gone"}]}, text, text, False) == \
        ("merged", 1, 1)
    assert merge_rows.locate({"copy": "y", "path": [{"key": "a"}]}, text, text, False) is None
    assert merge_rows.block_of({"copy": "y", "path": [{"key": "a"}]}, text, text, False) is None


def test_a_span_with_no_short_block_takes_its_whole_lines(monkeypatch):
    monkeypatch.setattr(merge_rows, "BLOCK_LINES", 1)
    text = "a = {\n\tb = 1\n\tc = 2\n}\n"
    s = text.index("b")
    assert merge_rows.own_place(text, (s, s + 5)) == (text.index("\tb"), text.index("\n\tc"))
    assert merge_rows.own_place(text, (len(text) - 2, len(text))) == (len(text) - 2, len(text))


def test_a_file_the_worker_lost_is_missing():
    assert merge_rows.own_block("no-such-key", {"span": [0, 0]}) == merge_rows.MISSING


def _loaded(key="k"):
    from pdxaudit import merge_cli
    from test_merge_cli_paths import _copy, _gathered
    text = "a = 1\nb = 2\n"
    f = _gathered(text, [_copy(size=len(text), ops=[[0, 11, "a = 1\nb = 3", False, None, "w"]])])
    merge_cli._build_file(f, None)
    f["choices"] = {"all": None, "nodes": {}, "own": [{"span": [0, 3], "text": "zzz"}]}
    merge_rows.load(key, f)
    return f


def test_a_decision_no_file_holds_shows_no_block_and_an_own_text_in_the_way_is_named():
    _loaded()
    try:
        assert merge_rows.view("k", {"copy": "y", "path": [{"key": "gone"}]}) == ("none", None, None)
        block = merge_rows.own_block("k", {"span": [4, 5]})
        assert block["problem"] == "it overlaps your own text for lines 1 to 1; remove that text first"
        assert block["span"] == [0, 11]
    finally:
        merge_rows._files.pop("k", None)
