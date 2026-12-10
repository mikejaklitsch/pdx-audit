"""Merge paths that the main tests do not reach."""
from pdxaudit import diff3, merge
from pdxaudit.merge import merge_texts


def test_code_after_a_node_skips_a_hash_inside_a_string():
    assert merge._code_after('a = 1 "x#y" # c', 5) == ' "x#y" '


def test_notes_are_the_comments_inside_a_node():
    text = "a = {\n\t# first\n\tb = 1 # second\n}"
    assert merge._notes(text, diff3.nodes(text)[0]) == ["first", "second"]


def test_template_keys_read_only_template_blocks():
    assert merge.template_keys("x = 1\nwindow = { }\ntemplate t { a = 1 }") == {"t": {"a": ("=", "1")}}


def test_vanillas_new_head_is_taken_under_the_mods_body():
    base = "type t = widget {\n\tsize = { 1 1 }\n}\n"
    ours = "type t = widget {\n\tsize = { 2 2 }\n}\n"
    theirs = "type t = button {\n\tsize = { 1 1 }\n}\n"
    r = merge_texts(base, ours, theirs, dialect=diff3.GUI)
    assert r.text == "type t = button {\n\tsize = { 2 2 }\n}\n"


def test_a_statement_with_no_neighbour_in_the_copy_goes_at_the_end():
    r = merge_texts("x = 1\n", "z = 9\n", "x = 1\ny = 2\n")
    assert r.text.endswith("y = 2\n")


def test_expand_gives_up_on_more_than_one_block():
    assert merge._expand("a = {}\nb = {}", "") is None


def test_expand_keeps_a_comment_after_a_child():
    assert merge._expand("a = { b = 1 # x\n c = 2 }", "") == "a = {\n\tb = 1 # x\n\tc = 2\n}"


MOVED_BASE = "card = {\n\thbox = {\n\t\tsize = 1\n\t\tbutton_regular = { a = 1 b = 1 c = 1 }\n\t}\n}\n"
MOVED_V13 = ("card = {\n\thbox = {\n\t\tsize = 1\n\t\tbutton_regular = { a = 1 b = 1 c = 1 }\n"
             "\t\tbutton_regular = { d = 1 e = 1 f = 1 }\n\t}\n}\n")
MOVED_OURS = ("card = {\n\thbox = {\n\t\tsize = 1\n\t}\n\tblock \"extra\" = {\n"
              "\t\tbutton_regular = { a = 1 b = 1 c = 1 }\n\t\tbutton_regular = { d = 1 e = 1 f = 1 }\n\t}\n}\n")
MOVED_THEIRS = "card = {\n\thbox = {\n\t\tsize = 1\n\t\tbutton_regular = { a = 1 b = 1 c = 2 }\n\t}\n}\n"


def test_a_moved_block_vanilla_dropped_before_old_is_open():
    r = merge_texts(MOVED_BASE, MOVED_OURS, MOVED_THEIRS, dialect=diff3.GUI, history=[MOVED_V13],
                    old=(MOVED_BASE, "1.2"))
    opened = [d for d in r.decisions if "before --old 1.2" in d.reason]
    assert [(d.kind, d.action) for d in opened] == [("vanilla_removed", merge.OPEN)]


def test_a_top_level_block_the_mod_moved_follows_vanillas_change_or_removal():
    base = "w = { a = 1 b = 1 c = 1 }\nx = 1\n"
    ours = "mine = {\n\tw = { a = 1 b = 1 c = 1 }\n}\nx = 1\n"
    changed = merge_texts(base, ours, "w = { a = 1 b = 1 c = 2 }\nx = 1\n")
    assert "w = { a = 1 b = 1 c = 2 }" in changed.text
    removed = merge_texts(base, ours, "x = 1\n")
    assert "w = {" not in removed.text


def test_a_using_line_of_an_unknown_template_is_taken_as_it_is():
    base = "w = {\n\ta = 1\n}\n"
    r = merge_texts(base, "w = {\n\ta = 2\n}\n", "w = {\n\tusing = X\n\ta = 1\n}\n", dialect=diff3.GUI,
                    templates={"Y": {"a": ("=", "1")}})
    assert r.text == "w = {\n\tusing = X\n\ta = 2\n}\n"


def test_a_comment_change_on_a_line_that_holds_more_code_is_left():
    base = "a = {\n\tx = 1 # old\n}\n"
    r = merge_texts(base, "a = {\n\tx = 1 y = 2\n}\n", "a = {\n\tx = 1 # new\n}\n", unwrap=True)
    assert r.text == "a = {\n\tx = 1 y = 2\n}\n"


def test_a_very_long_run_of_unmatched_statements_pairs_by_diff3():
    body = lambda v: "".join(f"\tk{i} = {v + i}\n" for i in range(501))
    base, ours, theirs = (f"a = {{\n{body(v)}}}\n" for v in (0, 1000, 2000))
    r = merge_texts(base, ours, theirs, unwrap=True)
    assert len(r.decisions) == 501


def test_vanillas_new_comment_inside_an_unchanged_block_is_carried():
    base = "a = {\n\tb = {\n\t\tx = 1 # old\n\t}\n}\n"
    r = merge_texts(base, base, base.replace("# old", "# new"), unwrap=True)
    assert "x = 1 # new" in r.text
