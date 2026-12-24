"""Qt-free rules for showing what the check of plain text found; the words and the shape are those of check_model.

"No hidden characters found" is said only when nothing at all was listed."""
from __future__ import annotations

from .check_model import Group, Line, Row, Verdict, one_line
from .metadata import text_hidden as t

ROWS = 500               # a text can hold a finding at every second character
KINDS = {t.TEXT: "Hidden text", t.DATA: "Hidden data", t.ORDER: "Changed reading order", t.JOINERS: "Several joiners in a row",
         t.MANY: "Many characters without a use here", t.CONTROL: "Control character", t.ALSO: "Can hide data"}

NOTHING = "No hidden characters found in these checks."
FOUND = "Hidden characters found. Places: %1."
ALSO = "Characters that can hide data: %1. They also have normal uses."
AGAIN = "Checked again: no hidden characters found in these checks."
AGAIN_ALSO = "Checked again. %1 of these characters are still in the copy."


def _characters(found: list[t.Finding]) -> int:
    return sum(f.end - f.start for f in found)


def verdict(report: t.Report) -> Verdict:
    lines: list[Line] = []
    if report.hidden:
        lines.append((FOUND, str(len(report.hidden))))
    if report.also:
        lines.append((ALSO, str(_characters(report.also))))
    return Verdict(lines or [(NOTHING,)], warning=bool(lines))


def copy_verdict(report: t.Report) -> Verdict:
    """report: of the copy that clean_text returned."""
    left = _characters(report.also)
    return Verdict([(AGAIN_ALSO, str(left)) if left else (AGAIN,)], warning=bool(left))


def _row(text: str, f: t.Finding, line: int) -> Row:
    what = one_line(f.text) if f.text else f"{f.size} bytes" if f.size else one_line(text[f.start:f.end])
    return Row((f"Line %1: {KINDS[f.kind]}: %2", str(line), what), text=f.text)


def groups(text: str, report: t.Report) -> list[Group]:
    """Hidden first, then the others; row n of a group belongs to finding n of its list. At most ROWS rows together."""
    out: list[Group] = []
    if report.spread:
        out.append(Group(("Read together",), [Row(("Hidden text: %1", one_line(report.spread)), text=report.spread)]))
    room = ROWS
    for title, found in (("Hidden (%1)", report.hidden), ("Also there (%1)", report.also)):
        shown = found[:room]
        rows = [_row(text, f, n) for f, n in zip(shown, t.line_numbers(text, [f.start for f in shown]))]
        room -= len(rows)
        if len(found) > len(rows):
            rows.append(Row(("and %1 more", str(len(found) - len(rows))), finding=False))
        if found:
            out.append(Group((title, str(len(found))), rows))
    return out
