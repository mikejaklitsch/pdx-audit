"""Highlighter paths the shipped grammar and theme do not reach: commented JSON,
blank theme selectors, selectors with ancestors, includes that name nothing,
captures that match nothing, and a rule that matches no text."""
import re

from pdxaudit import highlight
from pdxaudit.highlight import ROOT_SCOPE, highlighter


def test_jsonc_strips_comments_and_trailing_commas_but_not_strings(tmp_path):
    p = tmp_path / "t.json"
    p.write_text('{\n  // a note\n  "a": "x \\" // y", /* block */\n  "b": [1, 2,],\n}\n', encoding="utf-8")
    assert highlight._jsonc(p) == {"a": 'x " // y', "b": [1, 2]}


def test_a_theme_skips_blank_selectors_and_matches_ancestors(tmp_path, monkeypatch):
    (tmp_path / "t.json").write_text('{"tokenColors": [{"scope": "outer inner, ,", '
                                     '"settings": {"foreground": "#123456"}}]}', encoding="utf-8")
    monkeypatch.setattr(highlight, "SYNTAX", tmp_path)
    monkeypatch.setattr(highlight, "THEME_CHAIN", ("t.json",))
    theme = highlight._Theme()
    assert [r[0] for r in theme.rules] == [["outer", "inner"]]
    assert theme.style(("outer", "inner"))[0] == "#123456"
    assert theme.style(("other", "inner"))[0] is None


def test_includes_that_name_nothing_add_no_rules_and_bare_groups_expand():
    h = highlighter()
    assert h.flatten([{"include": "source.unknown#x"}, {"include": "#no_such_key"}], ROOT_SCOPE) == []
    [rule] = h.flatten([{"patterns": [{"match": "zzz", "name": "test.z"}]}], ROOT_SCOPE)
    assert rule.name == ("test.z",)


def test_captures_past_the_groups_or_empty_add_no_scope():
    h = highlighter()
    m = re.compile("(a)(b?)").search("a")
    tokens = []
    h._emit(tokens, "a", m, ("base",), {"1": {"name": "one"}, "2": {"name": "two"}, "5": {"name": "five"}},
            ROOT_SCOPE)
    assert tokens == [(0, 1, ("base", "one"))]


def test_a_rule_that_matches_no_text_does_not_stall_the_scan():
    h = highlighter()
    group = highlight._Group([highlight._Rule({"match": "(?=b)", "name": "look"}, ROOT_SCOPE, h)])
    tokens = []
    h._scan("ab", 0, 2, [(group, ("s",), ("s",))], tokens)
    assert tokens == [(0, 1, ("s",)), (1, 2, ("s",))]
