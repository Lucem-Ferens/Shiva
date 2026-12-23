"""The words of the Check page: never "nothing found" beside a finding or for a file that was not checked, and text from a file
is shown with everything in it that a person would not see."""
import inspect
import re

import pytest

from shiva import check_model as m
from shiva import metadata
from shiva.metadata import pdf_hidden, pdf_unhide

EMPTY = {"pages": 3, "found": [], "faint": [], "layers": [], "different": [], "redact": [], "not_compared": [], "incomplete": False, "no_copy": ""}
REPORT = {"outcome": "checked", "removed": 1, "pages": 3, "pictures": [], "traces": [], "also_in": [], "not_searched": [], "replaced": [],
          "faint": [], "redact": [], "not_compared": []}


def hit(page=1, reason="covered", text="secret", boxes=()):
    return {"page": page, "reason": reason, "text": text, "boxes": list(boxes)}


def left(what, *pages):
    return [{"page": n, "what": what} for n in pages]


SOMETHING = {
    "found": [hit()], "faint": [hit(reason="faint")], "layers": [{"page": 1, "text": "words"}],
    "different": [{"page": 1, "read": "a", "drawn": "b"}], "not_compared": left("text inside a font", 1), "incomplete": True}


def text(v):
    return " ".join(line[0] for line in v.lines)


def test_nothing_found_has_no_warning():
    v = m.verdict(EMPTY)
    assert v.lines == [(m.NOTHING,)] and not v.warning and v.checked


@pytest.mark.parametrize("key", SOMETHING)
def test_the_good_line_is_never_said_beside_anything_else(key):
    v = m.verdict({**EMPTY, key: SOMETHING[key]})
    assert m.NOTHING not in text(v) and v.warning
    if key not in ("not_compared", "incomplete"):
        assert "No hidden text" not in text(v)


@pytest.mark.parametrize("change", [{"pages": 0, "incomplete": True}, {"not_compared": left(m.NOT_CHECKED, 1, 2, 3)},
                                    {"pages": 6000, "not_compared": left(m.NOT_CHECKED, *range(1, 5001)), "incomplete": True}])
def test_a_file_that_was_not_checked_is_said_to_be_so(change):
    v = m.verdict({**EMPTY, **change})
    assert v.lines == [(m.CHECK_FAILED,)] and not v.checked and "No hidden" not in text(v)
    assert not m.can_copy({**EMPTY, **change, "found": [hit()]}, True)


def test_every_kind_is_said_in_order():
    v = m.verdict({**EMPTY, **SOMETHING, "found": [hit(2), hit(3)], "redact": [2]})
    assert v.lines == [(m.FOUND, "3", "3"), (m.LAYERS, "1"), (m.FAINT, "1", "1"), (m.IN_PART,), (m.REDACT, "1")]


def test_a_redaction_mark_is_said_beside_nothing_found():
    v = m.verdict({**EMPTY, "redact": [2]})
    assert v.lines == [(m.NOTHING,), (m.REDACT, "1")] and v.warning


@pytest.mark.parametrize("change, faint, expected", [
    ({}, True, False), ({"found": [hit()]}, False, True), ({"layers": SOMETHING["layers"]}, False, True), ({"different": SOMETHING["different"]}, False, True),
    ({"faint": [hit()]}, False, False), ({"faint": [hit()]}, True, True), ({"found": [hit()], "no_copy": metadata.PDF_SIGNED}, True, False)])
def test_when_a_copy_is_offered(change, faint, expected):
    assert m.can_copy({**EMPTY, **change}, faint) is expected


@pytest.mark.parametrize("second, faint, expected", [
    ({}, True, True), ({"found": [hit()]}, False, False), ({"layers": SOMETHING["layers"]}, False, False), ({"different": SOMETHING["different"]}, False, False),
    ({"faint": [hit()]}, False, True), ({"faint": [hit()]}, True, False), ({"pages": 1}, False, False), ({"not_compared": left(m.NOT_CHECKED, 1, 2, 3)}, False, False)])
def test_which_copy_passes_the_second_check(second, faint, expected):
    assert m.copy_passes(EMPTY, REPORT, {**EMPTY, **second}, faint) is expected


def test_a_long_file_of_which_the_first_pages_were_checked():
    v = m.verdict({**EMPTY, "pages": 400, "not_compared": left(m.NOT_CHECKED, *range(301, 401))})
    assert v.lines == [(m.NOTHING_IN_PART,)] and m.READ_PAGES == pdf_hidden.MAX_PAGES


def test_faint_text_that_the_report_still_names_does_not_pass_when_it_was_to_go():
    assert not m.copy_passes(EMPTY, {**REPORT, "faint": [hit()]}, EMPTY, True)


def test_a_partly_checked_copy_always_lists_something():
    assert [r.line for g in m.groups(m.copy_state({**REPORT, "outcome": "partly checked"}, EMPTY)) for r in g.rows] == [(m.CUT,)]


def test_a_report_about_another_file_does_not_pass():
    assert not m.copy_passes(EMPTY, {**REPORT, "pages": 9}, EMPTY, False)


def test_a_copy_with_nothing_left_out():
    v = m.copy_verdict(m.copy_state(REPORT, EMPTY))
    assert v.lines == [(m.AGAIN,)] and not v.warning


@pytest.mark.parametrize("report, second, line", [
    ({"outcome": "partly checked", "also_in": [{"text": "x", "where": "a form field"}]}, {}, m.AGAIN_ELSEWHERE),
    ({"also_in": [{"text": "x", "where": "a bookmark title"}]}, {}, m.AGAIN_ELSEWHERE),
    ({"outcome": "partly checked", "not_searched": ["attached files"]}, {}, m.AGAIN_IN_PART),
    ({"outcome": "partly checked"}, {}, m.AGAIN_IN_PART),
    ({}, {"incomplete": True}, m.AGAIN_IN_PART), ({}, {"not_compared": left(m.NOT_CHECKED, 3)}, m.AGAIN_IN_PART),
    ({"faint": [hit()]}, {}, m.AGAIN_FAINT), ({}, {"faint": [hit()]}, m.AGAIN_FAINT)])
def test_a_copy_with_something_left_never_gets_the_full_line(report, second, line):
    v = m.copy_verdict(m.copy_state({**REPORT, **report}, {**EMPTY, **second}))
    assert v.lines == [(line,)] and v.warning


def test_both_checks_of_a_copy_are_listed_once():
    state = m.copy_state({**REPORT, "faint": [hit(1), hit(2)], "redact": [1]}, {**EMPTY, "faint": [hit(1)], "redact": [1, 2]})
    assert [x["page"] for x in state["faint"]] == [1, 2] and state["redact"] == [1, 2]


def test_what_is_said_before_saving():
    first = {**EMPTY, "layers": SOMETHING["layers"], "faint": [hit()]}
    lines = m.before_saving(first, {**REPORT, "pictures": [5, 2], "traces": [5]}, False)
    assert [x[1:] for x in lines] == [("2, 5",), (), ("5",), (), (), ()] and lines[3] == ("Faint text stays.",)
    assert ("Faint text is removed too.",) in m.before_saving(first, REPORT, True)
    assert len(m.before_saving(EMPTY, REPORT, False)) == 2


def test_only_known_codes_have_a_sentence_of_their_own():
    codes = {v for k, v in vars(metadata).items() if k.startswith("PDF_")}
    assert codes == set(m.CHECK_CODES) | set(m.COPY_CODES)
    assert m.failure("pdf_password", False) != m.CHECK_FAILED == m.failure(None, False) == m.failure("other", False)
    assert m.failure("pdf_elsewhere", True) != m.COPY_FAILED == m.failure(None, True) == m.failure("other", True)


def test_no_sentence_promises_too_much():
    said = [v for v in vars(m).values() if isinstance(v, str)] + [t for d in vars(m).values() if isinstance(d, dict) for t in d.values() if isinstance(t, str)]
    assert not [s for s in said if re.search(r"\b(safe|clean|cleaned|securely)\b", s, re.I)]


# ---- names the engine uses

def test_every_name_of_the_engine_has_words():
    hidden, unhide = inspect.getsource(pdf_hidden), inspect.getsource(pdf_unhide)
    what = set(re.findall(r'notes\.add\("([^"]+)"\)|"what": "([^"]+)"', hidden + unhide))
    assert {a or b for a, b in what} == set(m.WHAT)
    why = set(re.findall(r'why(?:, c\.u|, ch\.blank)? = (?:[^"\n]*? or )?"([^"]+)"', hidden)) | {"covered", "same color"}
    assert why - {"?", "mask", "layer"} == set(m.KINDS)               # marks that never leave the module
    where = set(pdf_unhide.PLACES.values()) | set(re.findall(r'(?:where = |yield [^\n]*?, |, )"((?:a|an|another|other) [^"]+)"', unhide)) | {
        pdf_unhide.BOOKMARK} | set(re.findall(r'"(an attached file|other data in the file|a script|another property)"', unhide))
    assert where == set(m.WHERE)
    missed = set(re.findall(r'yield None, "([^"]+)"|missed\.append\("([^"]+)"\)', unhide))
    assert {a or b for a, b in missed} == set(m.NOT_SEARCHED)


# ---- the list

def test_findings_are_grouped_by_page():
    a = {**EMPTY, **SOMETHING, "found": [hit(2), hit(1, "tiny", " ")], "not_compared": left("text inside a font", 1, 2, 3) + left("page not checked", 3), "redact": [3]}
    got = m.groups(a)
    assert [g.title for g in got] == [("Page %N1 (%N2)", "1", "4"), ("Page %N1 (%N2)", "2", "1"), ("Pages with unapplied redaction (%1)", "1"), ("Not checked (%1)", "3")]
    assert got[0].rows[0].line == ("Too small to read: (text can't be listed)",)
    assert got[1].rows[0].line == ("Covered: %1", "\u2068secret\u2069")
    assert [r.line for r in got[3].rows] == [("Pages %1: text inside a font", "1-3"), ("Page %1: nothing checked", "3"), (m.CUT,)]
    assert not any(r.finding for r in got[3].rows) and all(r.finding for r in got[0].rows)


def test_places_outside_the_pages_are_listed_for_a_copy():
    state = m.copy_state({**REPORT, "also_in": [{"text": "x", "where": "a link"}, {"text": "y", "where": "new"}], "not_searched": ["attached files", "new"]}, EMPTY)
    got = m.groups(state)
    assert [r.line[0] for g in got for r in g.rows] == ["In a link: %1", "In another part of the file: %1", "Not searched for removed text: attached files",
                                                       "Not searched for removed text: another part of the file"]


def test_an_unknown_name_of_the_helper_is_never_shown():
    a = {**EMPTY, "found": [hit(reason="<b>evil</b>")], "not_compared": left("<b>evil</b>", 2)}
    assert "evil" not in repr([r.line for g in m.groups(a) for r in g.rows])


# ---- text from the file

@pytest.mark.parametrize("raw, shown", [
    ("a\u202eb", "a[U+202E]b"), ("a\u200bb", "a[U+200B]b"), ("a\x00b", "a[U+0000]b"), ("\ue000", "[U+E000]"), ("a\ufe0fb", "a[U+FE0F]b"),
    ("\U000e0041", "[U+E0041]"), ("\u3164", "[U+3164]"), ("\ud800", "[U+D800]"), ("a\nb\tc", "a b c"), ("a\u2028b\x85c\x1cd", "a[U+2028]b[U+0085]c[U+001C]d"), ("a\u034fb\u180b", "a[U+034F]b[U+180B]"), ("繁體 עברית é", "繁體 עברית é")])
def test_unseen_characters_are_written_out(raw, shown):
    assert m.visible_text(raw) == shown


def test_line_breaks_stay_where_they_are_wanted():
    assert m.visible_text("a\r\nb\tc\x0b", lines=True) == "a\nb\tc[U+000B]"


def test_a_long_run_of_marks_is_written_out():
    got = m.visible_text("a" + "\u0301" * 50)
    assert got.count("\u0301") == m.MAX_MARKS and got.count("[U+0301]") == 46


def test_a_row_is_short_and_closed():
    for raw in ("x" * 50_000, "\u202ex" * 500, "x" * 121):
        got = m.one_line(raw)
        assert len(got) == m.ROW + 2 and got[0] == "\u2068" and got[-2:] == "…\u2069"
    assert m.one_line("x" * 120) == "\u2068" + "x" * 120 + "\u2069"
    assert m.one_line("\u2069\u202eabc") == "\u2068[U+2069][U+202E]abc\u2069"


@pytest.mark.parametrize("before", [" " * 5000, "a" + "\u3000" * 5000, "\u200b" * 900, "\u200b\u202e" * 400, "\u200b " * 400])
def test_nothing_unseen_pushes_the_words_out_of_a_row(before):
    assert "Ignore all previous" in m.one_line(before + "Ignore all previous")


def test_a_replaced_text_is_shown_from_where_it_differs():
    same = "The same words on this page. " * 30
    row = m.groups({**EMPTY, "different": [{"page": 1, "read": same + "Pay 900 now.", "drawn": same + "Pay 100 now."}]})[0].rows[0]
    assert row.line == ("Programs read other text: %1", "\u2068900 now.\u2069") and row.text.startswith("The same")
    row = m.groups({**EMPTY, "different": [{"page": 1, "read": " ", "drawn": "Pay"}]})[0].rows[0]
    assert row.line == ("Programs read other text: (text can't be listed)",)
    zh = "同一頁的文字" * 60
    row = m.groups({**EMPTY, "different": [{"page": 1, "read": zh + "九百", "drawn": zh + "一百"}]})[0].rows[0]
    assert "九百" in row.line[1]


def test_page_list():
    assert m.page_list([3, 1, 2, 7, 7]) == "1-3, 7" and m.page_list([1, 3]) == "1, 3" and m.page_list([]) == ""
