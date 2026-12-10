"""The rules of diff3 one at a time: spelling, node shapes, pairing, the history
walk and how changes are attributed. Each test pins down a rule that the broader
tests in test_diff3.py run but do not check."""
from pdxaudit.diff3 import (GUI, _commented, _distinctive, _History, _settle, align, baseline, body,
                            compare, distance, nodes, norm_key, norm_value)

# Three blocks under one key, told apart by their `limit` selector. The current
# text holds them in the reverse order, each with a new value.
SEL_MINE = "x = { limit = { a } v = 1 } x = { limit = { b } v = 2 } x = { limit = { c } v = 3 }"
SEL_THEIRS = "x = { limit = { c } v = 4 } x = { limit = { b } v = 5 } x = { limit = { a } v = 6 }"
NAMED_MINE = 'w = { name = "x" s = 1 } w = { name = "y" s = 1 } w = { name = "z" s = 1 }'
NAMED_THEIRS = 'w = { name = "z" s = 2 } w = { name = "y" s = 2 } w = { name = "x" s = 2 }'


def _n(node):
    return None if node is None else (node.label, node.value)


def _rows(mod, *versions, **kw):
    return [(c.kind, c.path, _n(c.mod), _n(c.new), c.since) for c in compare(mod, list(versions), **kw)]


def _places(mod, *versions, **kw):
    """Where each change sits: its parent, the statement it follows, and the old one."""
    return [(c.kind, _n(c.parent), _n(c.after), _n(c.old)) for c in compare(mod, list(versions), **kw)]


def _history(*texts, base=None, dialect="script"):
    return _History([None if t is None else nodes(t) for t in texts], base, dialect)


def _level(*texts):
    return tuple(None if t is None else nodes(t) for t in texts)


def _is_b(n):
    return n.key == "b"


# Spelling

def test_logic_keywords_compare_in_upper_case():
    assert [norm_key(k) for k in ("not", "Or", "AND", "owner")] == ["NOT", "OR", "AND", "owner"]


def test_a_zero_has_no_sign_and_numbers_lose_insignificant_zeros():
    assert [norm_value(v) for v in ("-0", "+0", "-0.00", "+5", "1.50", "007", "abc")] == [
        "0", "0", "0", "5", "1.5", "7", "abc"]


# Node shapes

def test_no_text_has_no_nodes():
    assert nodes(None) == [] and nodes("") == []


def test_a_stray_closing_brace_is_skipped():
    [n] = nodes("a = 1 }")
    assert (n.kind, n.key, n.value, n.start, n.end, n.size) == ("stmt", "a", ("=", "1"), 0, 5, 1)


def test_a_raw_block_is_kept_as_its_text_on_one_line():
    [n] = nodes("in_breach_of = {\n  a = 1 }")
    assert (n.kind, n.key, n.value, n.start, n.end) == ("raw", "in_breach_of", "in_breach_of = { a = 1 }", 0, 26)


def test_a_weight_entry_reads_name_first():
    [n] = nodes("10 = army_heavy")
    assert (n.kind, n.key, n.value, n.weight) == ("stmt", "army_heavy", ("=", "10"), True)


def test_a_comment_can_hold_a_block():
    assert [(n.kind, n.key) for n in _commented("#a = { b = 1 }")] == [("block", "a")]
    assert [(n.kind, n.key) for n in _commented("#{ b = 1 }")] == [("block", "{}")]
    assert [(n.kind, n.key) for n in _commented("#x = {")] == [("block", "x")]
    assert [(n.kind, n.key) for n in _commented("#X = 1")] == [("stmt", "X")]


def test_the_body_of_text_without_a_block_is_the_text():
    top = nodes("a = 1 b = 2")
    assert body(top) is top


def test_a_distinctive_value_is_quoted_with_three_letters_or_digits():
    assert [_distinctive(n) for n in nodes('a = "abc" b = "ab" c = abc')] == ['"abc"', None, None]


# Pairing and distance

def test_repeated_blocks_pair_by_selector_in_script_and_by_place_in_gui():
    mine, theirs = nodes(SEL_MINE), nodes(SEL_THEIRS)
    assert distance(mine, theirs) == 3                 # each block changed one value
    assert distance(mine, theirs, GUI) == 5            # the outer two also differ in limit
    assert distance(nodes(f"w = {{ {SEL_MINE} }}"), nodes(f"w = {{ {SEL_THEIRS} }}"), GUI) == 5


def test_named_blocks_pair_by_name_out_of_order():
    assert distance(nodes(NAMED_MINE), nodes(NAMED_THEIRS)) == 3
    assert distance(nodes(NAMED_MINE), nodes(NAMED_THEIRS), GUI) == 3


def test_statements_settle_as_a_multiset():
    mine, theirs = nodes("b = 1 a = 2 b = 1 b = 2"), nodes("a = 2 b = 1 x = { a = 1 } a = 1 b = 1")
    assert align(mine, theirs) == [(1, 0), (2, 1), (3, 4)]
    assert _settle(mine, theirs, align(mine, theirs)) == ({0}, {4})
    assert distance(mine, theirs) == 4
    assert distance(nodes("x = { a = 2 } x = { a = 2 } b = 1"), nodes("b = 2 a = 1 b = 1 x = { a = 2 } b = 2")) == 5
    assert distance(nodes("a = 1 a = { b = 2 } a = 1 b = 1 a = 2"), nodes("a = 2 a = 1")) == 4


# History

def test_history_starts_after_the_last_version_without_text():
    assert _history(None, "a = 1", "a = 2").floor == 1


def test_matches_counts_each_node_once_and_none_outside_the_versions():
    h = _history("a = 1", "a = 1")
    assert h.matches(_level("a = 1 b = 1", "a = 1"), 0, lambda n: True) == 2
    assert h.matches(_level("a = 1", "a = 1"), 2, lambda n: True) == 0


def test_before_finds_the_statement_vanilla_no_longer_has():
    h = _history("b = 2", "b = 2")
    assert _n(h.before(1, _level("b = 2 b = 1", "b = 2"), "b")) == ("b", ("=", "1"))
    assert h.before(1, _level("c = 1", "b = 2"), "b") is None
    assert h.before(None, _level("b = 1", "b = 2"), "b") is None
    assert _history("a = 1", None, "a = 1").before(2, _level("b = 1", None, "b = 2"), "b") is None


def test_replaced_needs_a_version_before_the_change():
    h = _history("a = 1", "a = 1")
    level = _level("b = 1", "a = 1")
    assert h.replaced(None, level, "b") is False
    assert h.replaced(0, level, "b") is False
    assert _history("a = 1", None, "a = 1").replaced(2, _level("b = 1", None, "a = 1"), "b") is False


def test_held_at_baseline_needs_a_change_after_a_baseline_it_can_read():
    level = _level("b = 1", "b = 1")
    assert _history("a = 1", "a = 1").held_at_baseline(level, _is_b, 1) is False          # no baseline
    assert _history("a = 1", "a = 1", base=0).held_at_baseline(level, _is_b, None) is False
    three = _level("b = 1", "b = 1", "b = 1")
    assert _history("a = 1", "a = 1", "a = 1", base=1).held_at_baseline(three, _is_b, 1) is False
    assert _history("a = 1", "a = 1", "a = 1", base=1).held_at_baseline(three, _is_b, 2) is True
    assert _history("a = 1", "a = 1", base=5).held_at_baseline(level, _is_b, 6) is False
    assert _history("a = 1", "a = 1", base=2).held_at_baseline(_level("b = 1", "c = 1"), _is_b, 3) is False


def test_moved_out_and_removed_look_back_through_every_version():
    sig = nodes("b = 1")[0].sig
    h = _history("a = 1", "a = 1", "a = 1")
    assert h.moved_out(_level("b = 1", "c = 1", "c = 1"), sig) == 1
    assert h.removed(_level("b = 1", "c = 1", "c = 1"), _is_b) == 1
    assert _history("a = 1", "a = 1").moved_out(_level("b = 1", "b = 1"), sig) is None


def test_the_alignment_of_two_versions_is_kept_per_pair():
    h = _history("a = 1")
    a, b, c = nodes("p = 1 q = 1"), nodes("q = 1"), nodes("q = 1 p = 1")
    assert h._pair(a, b) is h._pair(a, b)
    assert h._pair(c, b) == {0: 0}
    assert h._pair(a, c) == {0: 1, 1: 0}


# Baseline


def test_baseline_skips_a_version_without_text():
    assert baseline("a = 1", [None, "a = 2", "a = 1"]) == 2


def test_baseline_pairs_in_the_dialect_it_is_given():
    mine = "x = { limit = { b } v = 4 } x = { limit = { a } v = 1 }"
    versions = ["x = { limit = { a } v = 3 }",
                "x = { limit = { c } v = 1 } x = { limit = { b } v = 4 } x = { limit = { a } v = 3 }"]
    assert baseline(mine, versions) == 0
    assert baseline(mine, versions, dialect=GUI) == 1
    # In GUI the copy saw the first block at its baseline, so lacking it is its own deletion.
    assert _rows(mine, *versions, dialect=GUI) == [
        ("mod_removed", (), None, ("x", (None, None)), None),
        ("mod_changed", ("x",), ("v", ("=", "1")), ("v", ("=", "3")), None)]


def test_compare_finds_the_baseline_the_way_it_compares():
    assert _rows("a = { x = 1 } c = 2", "b = { x = 1 } c = 1", "a = { x = 2 } c = 3") == [
        ("mod_changed", (), ("c", ("=", "2")), ("c", ("=", "3")), None),
        ("mod_changed", ("a",), ("x", ("=", "1")), ("x", ("=", "2")), None)]
    assert _rows("w = { a = 1 c = 2 }", "v = { a = 1 c = 1 }", "w = { a = 2 c = 3 }", unwrap=True) == [
        ("vanilla_changed", (), ("a", ("=", "1")), ("a", ("=", "2")), 1),
        ("both_changed", (), ("c", ("=", "2")), ("c", ("=", "3")), 1)]


# Attribution


def test_one_commented_statement_accounts_for_one_of_vanillas():
    mod = "w = {\n a = 1\n #b = 2\n}"
    assert _rows(mod, "w = { a = 1 }", "w = { a = 1 b = 2 b = 2 }") == [
        ("mod_removed", ("w",), None, ("b", ("=", "2")), None),
        ("vanilla_added", ("w",), None, ("b", ("=", "2")), 1)]
    assert _rows(mod, "w = { a = 1 }", "w = { a = 1 b = 2 c = 3 }") == [
        ("mod_removed", ("w",), None, ("b", ("=", "2")), None),
        ("vanilla_added", ("w",), None, ("c", ("=", "3")), 1)]


def test_a_missing_statement_goes_after_the_copys_statement_before_it():
    after_a = [("mod_removed", ("w", (None, None)), ("a", ("=", "1")), None)]
    assert _places("w = { a = 1 }", "w = { a = 1 b = 2 }") == after_a
    assert _places("w = {\n a = 1\n #b = 2\n}", "w = { a = 1 }", "w = { a = 1 b = 2 }") == after_a
    assert _places("w = { a = 1 }", "w = { a = 1 b = 2 }", "w = { a = 1 b = 3 }") == [
        ("removed_changed", ("w", (None, None)), ("a", ("=", "1")), ("b", ("=", "2")))]


def test_a_conflict_on_a_deleted_statement_holds_the_old_one():
    assert _places("w = { a = 1 b = 7 }", "w = { a = 1 b = 1 }", "w = { a = 1 }") == [
        ("both_changed", ("w", (None, None)), None, ("b", ("=", "1")))]


def test_an_addition_dates_from_the_version_that_made_it():
    assert _rows("w = { a = 1 }", "w = { a = 1 }", "w = { a = 1 b = 2 }", "w = { a = 1 b = 2 }") == [
        ("vanilla_added", ("w",), None, ("b", ("=", "2")), 1)]


def test_a_block_head_change_dates_from_the_head_alone():
    assert _rows("type t = button { a = 1 }", "type t = widget { a = 1 }",
                 "type t = container { a = 1 }", "type t = container { a = 2 }") == [
        ("both_changed", (), ("type t", ("=", "button")), ("type t", ("=", "container")), 1),
        ("vanilla_changed", ("type t",), ("a", ("=", "1")), ("a", ("=", "2")), 2)]


def test_a_statement_paired_with_a_block_dates_from_the_whole_block():
    assert _rows("w = { x = 1 }", "w = { x = { a = 2 } }", "w = { x = { a = 1 } }") == [
        ("both_changed", ("w",), ("x", ("=", "1")), ("x", (None, None)), 1)]


def test_a_block_new_in_the_last_version_has_no_older_contents():
    assert _rows("w = { x = { k = 5 } }", "w = { }", "w = { }", "w = { x = { k = 1 } }") == [
        ("mod_changed", ("w", "x"), ("k", ("=", "5")), ("k", ("=", "1")), None)]


def test_vanillas_deleted_text_inside_your_block_sits_in_that_block():
    mod = "w = { a = 1 my = { t = 1 } }"
    assert _rows(mod, "w = { a = 1 t = 1 }", "w = { a = 1 }") == [
        ("vanilla_removed", ("w", "my"), ("t", ("=", "1")), None, 1),
        ("mod_added", ("w",), ("my", (None, None)), None, None)]
    assert _places(mod, "w = { a = 1 t = 1 }", "w = { a = 1 }")[0][1] == ("my", (None, None))


def test_a_history_gap_stops_the_trail():
    # Vanilla deleted `b` and later put text back without it: the copy's `b` is its own.
    assert _rows("a = 1 b = 1", "b = 1 a = 1", None, "a = 1") == [("mod_added", (), ("b", ("=", "1")), None, None)]


def test_gui_pairs_repeated_blocks_by_place():
    rows = _rows(SEL_MINE, SEL_THEIRS, dialect=GUI)
    assert [r[1:4] for r in rows] == [
        (("x",), ("v", ("=", "1")), ("v", ("=", "4"))),
        (("x", "limit"), ("@items", ("a",)), ("@items", ("c",))),
        (("x",), ("v", ("=", "2")), ("v", ("=", "5"))),
        (("x",), ("v", ("=", "3")), ("v", ("=", "6"))),
        (("x", "limit"), ("@items", ("c",)), ("@items", ("a",)))]


def test_gui_history_follows_blocks_by_place():
    rows = _rows("x = { limit = { c } v = 1 } x = { limit = { b } v = 4 }",
                 "x = { limit = { b } v = 4 } x = { limit = { a } v = 3 }",
                 "x = { limit = { a } v = 1 } x = { limit = { a } v = 1 } x = { limit = { c } v = 1 }",
                 dialect=GUI)
    assert rows == [("vanilla_added", (), None, ("x", (None, None)), 1),
                    ("vanilla_changed", ("x",), ("v", ("=", "4")), ("v", ("=", "1")), 1),
                    ("vanilla_changed", ("x", "limit"), ("@items", ("b",)), ("@items", ("a",)), 1)]


# Moves and renames

def test_a_move_names_the_block_and_skips_values_without_a_host():
    assert _rows('w = { z = 1 q = "nohost" a = "hello" }', 'w = { z = 1 q = "nohost" a = "hello" }',
                 'w = { blk = { a = "hello" } }') == [
        ("vanilla_removed", ("w",), ("z", ("=", "1")), None, 1),
        ("vanilla_removed", ("w",), ("q", ('=', '"nohost"')), None, 1),
        ("vanilla_moved", ("w",), ("a", ('=', '"hello"')), ("blk", (None, None)), 1)]


def test_only_vanillas_removals_can_be_moves():
    assert _rows('w = { a = "hello" m = "mine1" }', 'w = { a = "hello" m = "theirs" }',
                 'w = { blk = { a = "hello" m2 = "mine1" } }') == [
        ("vanilla_moved", ("w",), ("a", ('=', '"hello"')), ("blk", (None, None)), 1),
        ("both_changed", ("w",), ("m", ('=', '"mine1"')), None, 1)]
    assert _rows('w = { a = 1 q = "hello" }', 'w = { a = 1 }', 'w = { a = 1 blk = { q = "hello" } }') == [
        ("vanilla_added", ("w",), None, ("blk", (None, None)), 1),
        ("mod_added", ("w",), ("q", ('=', '"hello"')), None, None)]


def test_a_rename_pairs_with_the_block_that_says_the_same():
    assert _rows("w = { old = { k = 1 } }", "w = { old = { k = 1 } }", "w = { q = 1 new = { k = 1 } }") == [
        ("vanilla_added", ("w",), None, ("q", ("=", "1")), 1),
        ("vanilla_renamed", ("w",), ("old", (None, None)), ("new", (None, None)), 1)]
    assert _rows("w = { z = 1 old = { k = 1 } }", "w = { z = 1 old = { k = 1 } }", "w = { new = { k = 1 } }") == [
        ("vanilla_removed", ("w",), ("z", ("=", "1")), None, 1),
        ("vanilla_renamed", ("w",), ("old", (None, None)), ("new", (None, None)), 1)]


def test_a_rename_drops_the_old_statement():
    assert _places("w = { o1 = { j = 1 } old = { k = 1 } }", "w = { o1 = { j = 1 } old = { k = 1 } }",
                   "w = { q = 1 new = { k = 1 } }")[-1] == ("vanilla_renamed", ("w", (None, None)), None, None)
    assert _places("w = { old = { k = 2 } }", "w = { old = { k = 1 } }",
                   "w = { q = { k = 3 } new = { k = 1 } }")[-1] == ("vanilla_renamed", ("w", (None, None)), None, None)


def test_a_block_you_deleted_is_not_the_old_half_of_a_rename():
    assert _rows("w = { a = 1 }", "w = { a = 1 b = { k = 1 } }", "w = { a = 1 b = { k = 2 } c = { k = 1 } }") == [
        ("removed_changed", ("w",), None, ("b", (None, None)), 1),
        ("vanilla_added", ("w",), None, ("c", (None, None)), 1)]
