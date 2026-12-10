"""Report helpers that the main tests do not reach: diffs of a missing side,
renamed and moved values, singular labels, and the rest of the terminal
rendering."""
import io

from pdxaudit import report
from pdxaudit.report import ColorWriter

DIM, GREEN, RED, CYAN, BOLD = "\033[2m", "\033[32m", "\033[31m", "\033[36m", "\033[1m"


def _render(text):
    buf = io.StringIO()
    w = ColorWriter(buf)
    w.write(text)
    w.flush()
    return buf.getvalue()


def test_a_diff_with_a_missing_side_says_which_side():
    assert report.diff_lines(None, "a") == ["+++ (new block, did not exist in old vanilla)\n"]
    assert report.diff_lines("a", None) == ["--- (block removed from vanilla)\n"]
    assert report.diff_summary(None, "a") == (0, 0, [])


def test_a_diff_summary_leaves_out_brace_only_lines():
    assert report.diff_summary("x = {\n}\na = 1", "x = {\n\t}\nb = 2") == (2, 2, ["  - a = 1", "  + b = 2"])


def test_a_label_with_no_rest_word_is_singular_throughout():
    assert report.count_label(1, "orphaned overrides") == "orphaned override"


def test_renamed_and_moved_values_name_the_new_place():
    assert report.value_pair("vanilla_renamed", "a = 1", "b = 1", "1.1") == ("**a = 1**", "renamed to b = 1  (1.1)")
    assert report.value_pair("vanilla_moved", "a = 1", "outer", None) == ("**a = 1**", "moved into outer")


def test_a_vanilla_line_without_a_patch_or_new_value_is_dim():
    assert _render("        vanilla:  deleted\n") == f"        {DIM}vanilla:\033[0m  {DIM}deleted\033[0m\n"


def test_verdicts_and_other_headings_render_in_their_colours():
    out = _render("**Action needed:** 2 changes\n**All overrides are current with vanilla.**\n"
                  "**No keys or references the mod uses were dropped by vanilla.**\n"
                  "### Block\n# Title\n---\n")
    lines = out.splitlines()
    assert lines[0].startswith(RED) and lines[1].startswith(GREEN) and lines[2].startswith(GREEN)
    assert lines[3] == f"{BOLD}Block\033[0m" and lines[4].startswith(f"{BOLD}\033[4mTitle")
    assert lines[5] == f"{DIM}{'─' * 40}\033[0m"


def test_diff_headers_hunks_and_context_lines():
    out = _render("```diff\n--- old/a\n+++ new/a\n@@ -1 +1 @@\n same\n```\n").splitlines()
    assert out == [f"{DIM}--- old/a\033[0m", f"{DIM}+++ new/a\033[0m", f"{CYAN}@@ -1 +1 @@\033[0m", " same"]


def test_flush_renders_a_last_line_without_a_newline_and_drops_a_fence():
    assert _render("## Tail") == f"{BOLD}{CYAN}Tail\033[0m"
    assert _render("```") == ""


def test_the_writer_passes_other_attributes_to_its_stream():
    buf = io.StringIO()
    buf.write("x")
    assert ColorWriter(buf).getvalue() == "x"
