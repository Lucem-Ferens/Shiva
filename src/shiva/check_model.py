"""Qt-free rules of the Check page: what the answers of the check mean in words, and how text from a file is shown.

A Line is (template, argument, ...): the page translates the template and then puts the arguments in, so text from a file is
never translated. "No hidden text found" is said only when nothing at all was found and at least one page was checked."""
from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass, field

from .metadata import PDF_ELSEWHERE, PDF_FORM, PDF_PASSWORD, PDF_RESTRICTED, PDF_SIGNED, PDF_SLOW

Line = tuple[str, ...]
NOT_CHECKED = "page not checked"        # pdf_hidden: nothing is known about this page
MAX_MARKS = 4                           # combining marks in a row; a longer run paints over the lines around it
ROW, TIP = 120, 300
READ_PAGES = 300                        # pdf_hidden looks at no more pages than this

KINDS = {"invisible": "Not drawn", "covered": "Covered", "same color": "Same colour as background", "tiny": "Too small to read",
         "outside": "Outside the page", "no shape": "Letters with no shape", "faint": "Faint"}
OTHER_KIND = "Hidden"
REPLACED, LAYER = "Programs read other text", "Searchable text on a scan"
WHAT = {
    NOT_CHECKED: "nothing checked", "unreadable content": "part of the page can't be read",
    "replacement text": "replacement text can't be compared", "text inside a font": "text inside a font",
    "text inside a pattern": "text inside a pattern", "text of a comment": "text of a comment",
    "text in a hidden comment or form field": "text in a hidden comment or form field",
    "comments and form fields": "comments and form fields", "forms nested too deep": "content nested too deeply",
    "text without an object": "some text", "too much text on top of other text": "too much overlapping text",
    "text used as a mask": "text used to cut out pictures"}
WHERE = {k: k for k in (
    "a comment", "a form field", "a link", "a description for screen readers", "a script", "another property", "a bookmark title",
    "an attached file", "other data in the file", "a drawing that no page shows", "a property list in a page")}
NOT_SEARCHED = {"attached files": "Not searched for removed text: attached files",
                "drawings that no page shows (too many)": "Not searched for removed text: unused drawings (too many)",
                "the rest of a very large file": "Not searched for removed text: the rest of a very large file"}
ELSEWHERE = "another part of the file"
CUT = "Part of the result was missing or cut off."

NO_COPY = {PDF_RESTRICTED: "This file restricts editing, so it is checked only. No copy is made.",
           PDF_SIGNED: "This PDF is signed. A copy would break the signature, so none is made.",
           PDF_FORM: "This kind of PDF form can't be copied, so it is checked only."}
CHECK_FAILED = "This file couldn't be checked."
CHECK_CODES = {PDF_PASSWORD: "This PDF needs a password to open, so it can't be checked.",
               PDF_SLOW: "The check took too long and was stopped."}
COPY_FAILED = ("No copy was made: the hidden text couldn't be removed with a result that passes the check.")
COPY_CODES = {**NO_COPY, PDF_PASSWORD: CHECK_CODES[PDF_PASSWORD], PDF_SLOW: "No copy was made: the file takes too long to check.",
              PDF_ELSEWHERE: "No copy was made: hidden text is also in another part of the file."}

NOTHING = "No hidden text found in these checks."
NOTHING_IN_PART = "Checked in part. No hidden text found in the parts that were checked."
FOUND = "Hidden text found. Places: %1. Pages affected: %2."
LAYERS = ("Programs read the searchable text on scanned pages. It was not compared with the picture. Pages affected: %1.")
FAINT = "Faint text found. Places: %1. Pages affected: %2. It is easy to miss."
IN_PART = "Part of this file was not checked."
REDACT = "Redaction marks were never applied. Text under them may still be there. Pages affected: %1."
AGAIN = "Checked again: no hidden text found in these checks."
AGAIN_FAINT = "Checked again. Faint text is still in the copy."
AGAIN_IN_PART = "Checked again in part. See the list."
AGAIN_ELSEWHERE = "Removed text still appears elsewhere in the copy."
STILL_FOUND = "No copy was made: the second check still found hidden text."
NOT_FINISHED = "No copy was made: the second check did not finish."


ABOUT_TITLE = "About the check"
ABOUT = (
    "In PDFs, the check looks for text that is covered, not drawn, the same colour as its background, too small, outside the page, or without a shape.",
    "It also lists faint (very pale) text, text that programs read differently from the page, and searchable text on scans.",
    "For example, in PDFs it does not find: a font that shows one letter and reads as another; a changed reading order; text cut to a thin strip or lost "
    "in a busy picture; faint text drawn as shapes; anything another viewer draws differently.",
    "\"No hidden text found\" and \"No hidden characters found\" are about these checks only.",
    "A file built to attack the program that reads it could make the check report nothing.",
    "A PDF copy leaves the empty space, which can show how long a text was, and fonts that list the characters used.",
    "The original file is never changed.")


# ------------------------------------------------------------------------------------------------ text from a file

# letters, signs and joiners without a shape that Unicode does not call format characters
_BLANK = {0x034F, 0x115F, 0x1160, 0x17B4, 0x17B5, 0x180B, 0x180C, 0x180D, 0x180F, 0x2800, 0x3164, 0xFFA0}
_SPACES = re.compile("[ \t\n\r\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000]+")
SCAN = 1000                             # characters read for one row, spaces counted once


def _unseen(c: str) -> bool:
    n = ord(c)
    return (unicodedata.category(c) in ("Cc", "Cf", "Cn", "Co", "Cs", "Zl", "Zp") or n in _BLANK
            or 0xFE00 <= n <= 0xFE0F or 0xE0100 <= n <= 0xE01EF)


def visible_text(text: str, lines: bool = False) -> str:
    """The text with everything a person would not see written out, such as [U+202E]. lines: keep line breaks and tabs."""
    out: list[str] = []
    marks = 0
    for c in text.replace("\r\n", "\n") if lines else _SPACES.sub(" ", text).strip(" "):
        marks = marks + 1 if unicodedata.category(c) in ("Mn", "Me") else 0
        if lines and c in "\n\t":
            out.append(c)
        elif _unseen(c) or marks > MAX_MARKS:
            out.append(f"[U+{ord(c):04X}]")
        else:
            out.append(c)
    return "".join(out)


def one_line(text: str, limit: int = ROW) -> str:
    """For a row, a tool tip or a file name: cut, and closed in marks that keep right-to-left text from moving the words around it."""
    text = _SPACES.sub(" ", text).strip(" ")
    shown = _short_runs(visible_text(text[:SCAN]))
    if len(shown) > limit or len(text) > SCAN:
        shown = shown[:limit - 1] + "…"
    return f"\u2068{shown}\u2069"


def _short_runs(shown: str) -> str:
    """Unseen characters in a row take the place of one, so that they cannot push the words behind them out of the row."""
    return re.sub(r"(\[U\+[0-9A-F]{4,6}\])((?: ?\[U\+[0-9A-F]{4,6}\]){2,})", lambda r: f"{r[1]}[+{r[2].count('[')}]", shown)


def page_list(pages) -> str:
    """1, 2, 3, 7 -> "1-3, 7"."""
    out: list[list[int]] = []
    for n in sorted(set(pages)):
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in out)


# ------------------------------------------------------------------------------------------------ the verdict

@dataclass(frozen=True)
class Verdict:
    lines: list[Line]
    warning: bool = True                # icon and border; False only for a check that found nothing and left nothing out
    checked: bool = True                # False: there is nothing to show beside it


def _pages(items) -> str:
    return str(len({x["page"] for x in items}))


def _nothing_checked(a: dict) -> bool:
    listed = {x["page"] for x in a["not_compared"] if x["what"] == NOT_CHECKED}
    return a["pages"] < 1 or listed >= set(range(1, min(a["pages"], READ_PAGES) + 1))


def _redact(a: dict) -> list[Line]:
    return [(REDACT, str(len(a["redact"])))] if a["redact"] else []


def verdict(a: dict) -> Verdict:
    """a: the answer of runner.inspect_bytes."""
    if _nothing_checked(a):
        return Verdict([(CHECK_FAILED,)], checked=False)
    lines: list[Line] = []
    hits = a["found"] + a["different"]
    if hits:
        lines.append((FOUND, str(len(hits)), _pages(hits)))
    if a["layers"]:
        lines.append((LAYERS, _pages(a["layers"])))
    if a["faint"]:
        lines.append((FAINT, str(len(a["faint"])), _pages(a["faint"])))
    part = bool(a["not_compared"] or a["incomplete"])
    if not lines:
        first = NOTHING_IN_PART if part else NOTHING
        return Verdict([(first,), *_redact(a)], warning=part or bool(a["redact"]))
    return Verdict(lines + ([(IN_PART,)] if part else []) + _redact(a))


def can_copy(a: dict, faint: bool) -> bool:
    """Whether there is something to take out of this file. faint: the box for faint text is ticked."""
    return not a["no_copy"] and not _nothing_checked(a) and bool(a["found"] or a["different"] or a["layers"] or faint and a["faint"])


def copy_passes(first: dict, report: dict, second: dict, faint: bool) -> bool:
    """Whether the copy may be offered. second: the answer of a new helper about the finished copy."""
    return (first["pages"] == report["pages"] == second["pages"] and not _nothing_checked(second)
            and not (second["found"] or second["different"] or second["layers"] or faint and (second["faint"] or report["faint"])))


def copy_state(report: dict, second: dict) -> dict:
    """What is still to be said about a copy that passed: the lists of both checks together."""
    out = {k: list(second[k]) for k in ("faint", "not_compared")}
    for k, seen in out.items():
        name = "text" if k == "faint" else "what"
        known = {(x["page"], x[name]) for x in seen}
        seen += [x for x in report[k] if (x["page"], x[name]) not in known]
    named = report["also_in"] or report["not_searched"] or out["not_compared"]
    return {"pages": second["pages"], "found": [], "different": [], "layers": [], **out, "redact": sorted({*second["redact"], *report["redact"]}),
            "incomplete": second["incomplete"] or report["outcome"] != "checked" and not named, "also_in": report["also_in"], "not_searched": report["not_searched"]}


def copy_verdict(state: dict) -> Verdict:
    """state: from copy_state."""
    part = bool(state["not_compared"] or state["incomplete"] or state["not_searched"])
    lines: list[Line] = [(text,) for text, on in ((AGAIN_ELSEWHERE, state["also_in"]), (AGAIN_FAINT, state["faint"]), (AGAIN_IN_PART, part)) if on]
    full = not lines
    return Verdict((lines or [(AGAIN,)]) + _redact(state), warning=not full or bool(state["redact"]))


def failure(code: str | None, copying: bool) -> str:
    """The sentence for an error of the check or of the copy. The message of the error itself is never shown."""
    return COPY_CODES.get(code or "", COPY_FAILED) if copying else CHECK_CODES.get(code or "", CHECK_FAILED)


def before_saving(first: dict, report: dict, faint: bool) -> list[Line]:
    """What the copy loses or keeps, one short line each."""
    lines: list[Line] = []
    if report["pictures"]:
        lines.append(("⚠ Warning: each page listed becomes a picture and loses its comments, links and form fields. Page numbers: %1.", page_list(report["pictures"])))
    if first["layers"]:
        lines.append(("In a copy, scanned pages lose their searchable text.",))
    if report["traces"]:
        lines.append(("Traces of hidden text stay visible. Page numbers: %1.", page_list(report["traces"])))
    if first["faint"]:
        lines.append(("Faint text is removed too." if faint else "Faint text stays.",))
    lines.append(("Removed: document properties and text for screen readers.",))
    lines.append(("Not removed, if present: attachments, scripts, picture metadata, and comments on pages that stay text.",))
    return lines


# ------------------------------------------------------------------------------------------------ the list

@dataclass(frozen=True)
class Row:
    line: Line                          # its argument, if any, is safe to show in one line
    page: int = 0                       # 0: no page belongs to it
    text: str = ""                      # what programs read there, as it came from the file
    drawn: str | None = None            # what the page shows instead, for replaced text
    boxes: tuple = ()
    finding: bool = True                # False: something that was not checked or only named
    span: tuple = ()                    # in plain text: the first and the last position


@dataclass(frozen=True)
class Group:
    title: Line
    rows: list[Row] = field(default_factory=list)


def _finding(kind: str, x: dict) -> Row:
    text = x["text"]
    return Row((f"{kind}: %1", one_line(text)) if text.strip() else (f"{kind}: (text can't be listed)",), x["page"], text, None,
               tuple(tuple(b) for b in x.get("boxes", ())))


def _replaced(x: dict) -> Row:
    """Both texts are those of the whole page; the row starts at the word where they part."""
    read, drawn = (_SPACES.sub(" ", x[k]).strip(" ") for k in ("read", "drawn"))
    start = len(os.path.commonprefix([read, drawn]))
    start = max(start - 20, read.rfind(" ", 0, start) + 1)
    row = _finding(REPLACED, {"page": x["page"], "text": read[start:]})
    return Row(row.line, x["page"], x["read"], x["drawn"])


def groups(a: dict) -> list[Group]:
    """The list beside the page picture. a: an answer of the check, or copy_state for a copy."""
    by_page: dict[int, list[Row]] = {}
    for x in a["found"]:
        by_page.setdefault(x["page"], []).append(_finding(KINDS.get(x["reason"], OTHER_KIND), x))
    for x in a["different"]:
        by_page.setdefault(x["page"], []).append(_replaced(x))
    for x in a["layers"]:
        by_page.setdefault(x["page"], []).append(_finding(LAYER, x))
    for x in a["faint"]:
        by_page.setdefault(x["page"], []).append(_finding(KINDS["faint"], x))
    out = [Group(("Page %N1 (%N2)", str(n), str(len(rows))), rows) for n, rows in sorted(by_page.items())]
    if a["redact"]:
        out.append(Group(("Pages with unapplied redaction (%1)", str(len(a["redact"]))),
                         [Row(("Page %N1", str(n)), n, finding=False) for n in a["redact"]]))
    if a.get("also_in"):
        out.append(Group(("Still elsewhere in the copy (%1)", str(len(a["also_in"]))),
                         [Row((f"In {WHERE.get(x['where'], ELSEWHERE)}: %1", one_line(x["text"])), 0, x["text"], finding=False) for x in a["also_in"]]))
    rows = _left_out(a)
    if rows:
        out.append(Group(("Not checked (%1)", str(len(rows))), rows))
    return out


def _left_out(a: dict) -> list[Row]:
    places: dict[str, list[int]] = {}
    for x in a["not_compared"]:
        places.setdefault(WHAT.get(x["what"], ELSEWHERE), []).append(x["page"])
    rows = [Row((f"Page %1: {what}" if len(set(pages)) == 1 else f"Pages %1: {what}", page_list(pages)), min(pages), finding=False)
            for what, pages in sorted(places.items(), key=lambda kv: (min(kv[1]), kv[0]))]
    rows += [Row((NOT_SEARCHED.get(x, f"Not searched for removed text: {ELSEWHERE}"),), finding=False) for x in a.get("not_searched", ())]
    return rows + ([Row((CUT,), finding=False)] if a["incomplete"] else [])
