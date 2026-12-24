"""Qt-free rules of the check of plain text: which bytes are text, and how the findings are shown. The words and the shape are
those of check_model.

"No hidden characters found" is said only when nothing at all was listed."""
from __future__ import annotations

import unicodedata

from .check_model import MAX_MARKS, Group, Line, Row, Verdict, one_line
from .metadata import text_hidden as t

LIMIT = 5 * 1024 * 1024
ROWS = 500               # a text can hold a finding at every second character
AROUND = 300             # characters shown before and after a finding
CODES = 12               # of a longer run, only so many are written out
MARKUP = {".html", ".htm", ".svg", ".xml", ".md"}
PROGRAMS = {".bat", ".c", ".cmd", ".cpp", ".cs", ".css", ".go", ".h", ".htm", ".html", ".java", ".js", ".json", ".jsx", ".kt", ".lsp", ".lua", ".php", ".pl",
            ".ps1", ".py", ".r", ".rb", ".rs", ".sh", ".sql", ".svg", ".swift", ".toml", ".ts", ".tsx", ".vb", ".xml", ".yaml", ".yml"}
KINDS = {t.TEXT: "Hidden text", t.DATA: "Hidden data", t.ORDER: "Changed reading order", t.JOINERS: "Several joiners in a row",
         t.MANY: "Character without a use here", t.CONTROL: "Control character", t.ALSO: "Can hide data"}

NOTHING = "No hidden characters found in these checks."
FOUND = "Hidden characters found. Places: %1."
ALSO = "Characters that can hide data. Places: %1. They also have normal uses."
AGAIN = "Checked again: no hidden characters found in these checks."
AGAIN_ALSO = "Checked again. Characters that can hide data are still in the copy. Places: %1."
AS_TEXT = "Checked as text, not as a PDF."
ONLY_CHARACTERS = "Only characters were checked. Text in comments or hidden parts is not reported."
ONLY_PLAIN = "Only the plain text was checked, not the formatting."
CODE = "If this is program code, the copy may behave differently."
ALSO_WARNING = "⚠ Warning: this can change line breaks, reading order or how a name is written."
ORDER_WARNING = "⚠ Warning: the copy can change the reading order of Hebrew or Arabic text."
CONTROLS = "Control characters can be part of the text's format. The copy may not work as before."
NO_COPY = "No copy was made: the characters couldn't be removed with a result that passes the check."
NO_TEXT = "Only PDF and Unicode text files can be checked."
NOT_UNICODE = "This file isn't Unicode text, so it can't be checked. Save it as UTF-8 first, for example in Notepad."
RICH_TEXT = "RTF files can't be checked: they can hide text in ways this check doesn't see."
TOO_LARGE = "Text larger than 5 MB can't be checked."

ABOUT = (
    "In text files, the check looks for characters that programs read and you don't see, and shows the text they carry when it can decode it.",
    "\"Can hide data\" means a character that also has normal uses, for example in Arabic or Khmer text and in Japanese names. The copy keeps it unless you tick the box. "
    "Characters from private areas of fonts are always kept.",
    "For example, in text files it does not find: single hidden characters spread over a text in Persian, Hindi or Thai; look-alike letters; different kinds of spaces; "
    "one hidden character after each emoji, symbol or number; characters written as codes, such as \\u200b or &#8203;; hidden parts of a web page; instructions in plain sight.")


class NotText(Exception):
    """Its message is the sentence for the page."""


def decode(data: bytes, name_ending: str) -> tuple[str, str]:
    """(text, codec): encoding the text again gives the same bytes, a byte order mark included."""
    if name_ending == ".rtf" or data.startswith(b"{\\rtf"):
        raise NotText(RICH_TEXT)
    codec = {b"\xff\xfe": "utf-16-le", b"\xfe\xff": "utf-16-be"}.get(data[:2], "utf-8")
    if codec == "utf-8" and b"\0" in data:
        raise NotText(NO_TEXT)
    if len(data) > LIMIT:
        raise NotText(TOO_LARGE)
    try:
        text = data.decode(codec)
    except UnicodeDecodeError:
        raise NotText(NOT_UNICODE) from None
    if "\0" in text:
        raise NotText(NO_TEXT)
    if any(mark in text for mark in ("\x1b$B", "\x1b$@", "\x1b(J")):          # ISO-2022-JP: a copy without these could not be read
        raise NotText(NOT_UNICODE)
    return text, codec


def verdict(report: t.Report) -> Verdict:
    lines: list[Line] = []
    if report.hidden:
        lines.append((FOUND, str(len(report.hidden))))
    if report.also:
        lines.append((ALSO, str(len(report.also))))
    return Verdict(lines or [(NOTHING,)], warning=bool(report.hidden))          # the others are often normal writing


def copy_verdict(report: t.Report) -> Verdict:
    """report: of the copy that clean_text returned."""
    left = len(report.also)
    return Verdict([(AGAIN_ALSO, str(left)) if left else (AGAIN,)], warning=False)


def _row(text: str, f: t.Finding, line: int) -> Row:
    if f.size:
        return Row(("Line %1: Hidden data, bytes: %2", str(line), str(f.size)), span=(f.start, f.end))
    return Row((f"Line %1: {KINDS[f.kind]}: %2", str(line), one_line(f.text or text[f.start:f.end])), text=f.text, span=(f.start, f.end))


def groups(text: str, report: t.Report) -> list[Group]:
    """Hidden first, then the others; row n of a group belongs to finding n of its list. At most ROWS rows together."""
    out: list[Group] = []
    if report.spread:
        out.append(Group(("Spread through the text",), [Row(("Hidden text: %1", one_line(report.spread)), text=report.spread,
                                                    span=(report.hidden[0].start, report.hidden[0].end))]))
    room = ROWS
    for title, found in (("Hidden (%1)", report.hidden), ("With normal uses (%1)", report.also)):
        shown = found[:room]
        rows = [_row(text, f, n) for f, n in zip(shown, t.line_numbers(text, [f.start for f in shown]))]
        room -= len(rows)
        if len(found) > len(rows):
            rows.append(Row(("and %1 more", str(len(found) - len(rows))), finding=False))
        if found:
            out.append(Group((title, str(len(found))), rows))
    return out


def removable(text: str, report: t.Report) -> int:
    """How many of the "also" characters the box takes out."""
    return sum(t.can_remove(text[i]) for f in report.also for i in range(f.start, f.end))


def notes(ending: str | None, copies: bool, report: t.Report) -> list[str]:
    """What this check leaves out for this kind of file, and what a copy can do to it. ending: None for pasted text."""
    lines = [ONLY_PLAIN] if ending is None else [ONLY_CHARACTERS] if ending in MARKUP else []
    if copies and any(f.kind == t.CONTROL for f in report.hidden):
        lines.append(CONTROLS)
    elif copies and ending in PROGRAMS:
        lines.append(CODE)
    return lines


def excerpt(text: str, report: t.Report, span: tuple[int, int]) -> tuple[str, str, str]:
    """The text before a finding, the finding, and the text after it, with everything that is listed written out."""
    start, end = span
    low, high = max(0, start - AROUND), min(len(text), end + AROUND)
    spots = {f.start: f.end for f in (*report.hidden, *report.also) if f.end > low and f.start < high}
    for f_start in [s for s in spots if s < low]:          # a run that begins before the excerpt
        spots[low] = spots.pop(f_start)
    return _shown(text, low, start, spots), _shown(text, start, end, spots), _shown(text, end, high, spots)


def _shown(text: str, i: int, end: int, spots: dict[int, int]) -> str:
    out: list[str] = []
    marks = 0
    while i < end:
        c = text[i]
        stop = min(spots.get(i, i), end)
        if stop > i:
            out += [f"[U+{ord(x):04X}]" for x in text[i:min(stop, i + CODES)]]
            if stop - i > CODES:
                out.append(f"[+{stop - i - CODES}]")
            i, marks = stop, 0
            continue
        kind = unicodedata.category(c)
        marks = marks + 1 if kind in ("Mn", "Me") else 0
        control = kind == "Cc" and c not in "\t\n\r\f" or unicodedata.bidirectional(c) in ("LRE", "RLE", "LRO", "RLO", "PDF", "LRI", "RLI", "FSI", "PDI")
        out.append(f"[U+{ord(c):04X}]" if control or marks > MAX_MARKS else c)
        i += 1
    return "".join(out).replace("\r\n", "\n").replace("\r", "\n")
