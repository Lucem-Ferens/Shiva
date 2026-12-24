"""Find characters in plain text that a program reads and a person does not see, and leave them out of a copy.

inspect_text(text) -> Report: "hidden" (always left out of a copy), "also" (can hide data, but has normal uses too).
clean_text(text, also) -> the text without them, or None when the result does not pass its own check.

The place decides, not the character alone: a joiner in a Persian word is normal writing, the same one between Latin letters is
not. A character that cannot be seen itself never counts as the place that explains another one.

Ranges are written as numbers, never as "unassigned": Python's Unicode data is older than some visible emoji.

Not found:
- one bit per joiner, per emoji or symbol with a selector, or per line end
- soft hyphens between letters, one zero-width space at the start or end of a line, and direction marks on a line of Latin words in a
  text that is mostly right-to-left: web pages are full of them (listed under "also")
- direction marks or zero-width spaces, fewer than 8 different ones in a row, on a line that also has a letter of a script that
  uses them; a character that keeps two letters of a joining script apart (listed under "also"); single direction marks
  between numbers, when such a letter stands elsewhere in the text
- bytes in variation selectors that are not UTF-8 text, when each selector is in a possible place (listed under "also")
- one blank letter between two characters that can be seen (listed under "also"); the few letters and signs that are drawn blank by design
- selectors that spell text only in pieces shorter than READ_FROM
- different kinds of spaces, spaces at line ends, look-alike letters, escapes that are written out, instructions in plain sight"""
from __future__ import annotations

import re
import unicodedata
from bisect import bisect_right
from collections import Counter
from functools import lru_cache
from typing import NamedTuple

TEXT, DATA, ORDER, JOINERS, MANY, CONTROL = "hidden text", "hidden data", "changed order", "joiner run", "many without a reason", "control character"
ALSO = "also"
MANY_FROM = 8            # this many characters without a reason in one text are taken as data
READ_FROM = 8            # selectors of a whole text that spell this many readable characters in a row, a letter among them, are taken as data
PASSES = 10

# Every character a copy may ever leave out. Written by hand and apart from the rules below, which are checked against it.
# Not in it: private use characters, because fonts give them a visible shape (names in Chinese, icons).
_REMOVABLE = re.compile(
    "[\x00-\x08\x0b\x0e-\x1f\x7f-\x9f\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b-\u200f\u202a-\u202e"
    "\u2060-\u206f\u2800\u3164\ud800-\udfff\ufdd0-\ufdef\ufe00-\ufe0f\ufeff\uffa0\ufff0-\ufffb\ufffe\uffff"
    "\U00013430-\U0001343f\U0001bca0-\U0001bca3\U0001d173-\U0001d17a\U000e0000-\U000e0fff"
    + "".join(chr(plane * 0x10000 + 0xFFFE) + chr(plane * 0x10000 + 0xFFFF) for plane in range(1, 17)) + "]")
# what the rules look at: the same, and private use, which is only listed
_LOOK = re.compile(_REMOVABLE.pattern[:-1] + "\ue000-\uf8ff\U000f0000-\U0010ffff]")
_READABLE = re.compile("[^\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ufffd]+")
_SELECTORS = re.compile("[\ufe00-\ufe0f\U000e0100-\U000e01ef]+")
_TOUCHING = re.compile("[\u061c\u200b\u200e\u200f\u202a-\u202c\u2060\u2066-\u2069]{8,}")          # 8: MANY_FROM
_ENDS = "\n\r\u2028\u2029"
_BREAK = re.compile("[\n\r\u2028\u2029]")
_FLAGS = re.compile("(?<=\U0001f3f4)\U000e0067\U000e0062(?:\U000e0065\U000e006e\U000e0067|\U000e0073\U000e0063\U000e0074|"
                    "\U000e0077\U000e006c\U000e0073)\U000e007f")          # England, Scotland, Wales

# words of Unicode character names: scripts whose letters join, or that stack letters with a virama
_JOINING = frozenset(
    "ADLAM AHOM AKURU ARABIC BALINESE BATAK BENGALI BHAIKSUKI BRAHMI CHAKMA CHORASMIAN DOGRA GONDI GRANTHA GUJARATI GURMUKHI "
    "HANUNOO HEBREW JAVANESE KAITHI KANNADA KAWI KHAROSHTHI KHMER KHOJKI KHUDAWADI MALAYALAM MANDAIC MANICHAEAN MEETEI MODI MONGOLIAN "
    "MYANMAR NAGARI NEWA NKO ORIYA PAHLAVI PHAGS REJANG ROHINGYA SAURASHTRA SHARADA SIDDHAM SINHALA SOGDIAN SOYOMBO SUNDANESE "
    "SYLOTI SYRIAC TAGALOG TAKRI TAMIL TELUGU THAM TIFINAGH TIRHUTA UYGHUR VEDIC ZANABAZAR".split())
_NO_SPACES = frozenset("THAI LAO KHMER MYANMAR TIBETAN TAI THAM JAVANESE BALINESE".split())      # written without spaces between words
_SIGNS = frozenset("#*\u203c\u2049\u2139\u3030\u303d0123456789")          # take an emoji selector, besides symbols
_JOINER = "\u200c\u200d"
_MARKS = frozenset("\u061c\u200e\u200f\u2066\u2067\u2068\u2069\u202a\u202b\u202c")


class Finding(NamedTuple):
    start: int
    end: int
    kind: str
    text: str = ""       # what the characters spell, if they do
    size: int = 0        # else the number of bytes they hold, if they can hold bytes


class Report(NamedTuple):
    hidden: list[Finding]
    also: list[Finding]
    spread: str = ""     # what all selectors of the text spell together, when each one alone looks normal


# ------------------------------------------------------------------------------------------------ what stands beside it

@lru_cache(maxsize=4096)
def _words(c: str) -> frozenset[str]:
    """The words of the name of a character that can be seen; empty for one that cannot, and for no character."""
    if not c or _REMOVABLE.match(c) or unicodedata.category(c) == "Cf":
        return frozenset()
    return frozenset(re.split("[ -]|(?=NAGARI)", unicodedata.name(c, "")))          # two scripts have names that end so


def _joins(c: str) -> bool:
    return not _JOINING.isdisjoint(_words(c))


def _symbol(c: str) -> bool:
    """An emoji, or a symbol that may be one."""
    return bool(c) and not c.isascii() and not _REMOVABLE.match(c) and (unicodedata.category(c) in ("So", "Sm") or "\U0001f000" <= c <= "\U0001fffd")


def _ideograph(c: str) -> bool:
    return "\u3400" <= c <= "\u9fff" or "\uf900" <= c <= "\ufaff" or "\U00020000" <= c <= "\U0003fffd"


def _jamo(c: str) -> bool:
    return bool(c) and not _REMOVABLE.match(c) and ("\u1100" <= c <= "\u11ff" or "\ua960" <= c <= "\ua97f" or "\ud7b0" <= c <= "\ud7ff")


def _word_sign(c: str) -> bool:
    return bool(c) and not c.isspace() and not _REMOVABLE.match(c)


class _Line:
    """What a line has among the characters that can be seen; each answer is worked out once, when it is asked for."""

    def __init__(self, text: str, start: int, end: int, whole: _Line | None = None):
        self.end = end
        self.opened: list[tuple[int, str]] = []      # direction controls that are not closed yet
        self._isolates = 0
        self._whole = whole
        self._text, self._start = text, start
        self._chars: set[str] | None = None
        self._known: dict[str, bool] = {}
        self._mostly: bool | None = None

    def has(self, what: str) -> bool:
        if what not in self._known:
            if self._chars is None:
                self._chars = set(self._text[self._start:self.end])
            self._known[what] = any(_HAS[what](c) for c in self._chars)
        return self._known[what]

    def right_to_left(self, before: str, after: str) -> bool:
        """A line with numbers and no letters takes the direction of the text around it, and so does a line of Latin words when
        most letters of the text are right-to-left; except for marks that touch each other."""
        if self.has("right to left"):
            return True
        if self._whole is None or before in _MARKS or after in _MARKS:
            return False
        if self.has("latin"):
            return self._whole.mostly_right_to_left()
        return self.has("number") and not self.has("letter") and self._whole.has("right to left")

    def mostly_right_to_left(self) -> bool:
        if self._mostly is None:
            letters = {c: n for c, n in Counter(self._text).items() if _HAS["letter"](c)}
            self._mostly = 2 * sum(n for c, n in letters.items() if _HAS["right to left"](c)) > sum(letters.values())
        return self._mostly

    def closes(self, i: int, c: str) -> int:
        """Keep the direction controls of the line in pairs: the position of the one that c, at i, closes, or -1."""
        if c in "\u202a\u202b\u202d\u202e\u2066\u2067\u2068":
            self.opened.append((i, c))
            self._isolates += c >= "\u2066"
        elif c == "\u202c" and self.opened and self.opened[-1][1] < "\u2066":
            return self.opened.pop()[0]
        elif c == "\u2069" and self._isolates:          # it also ends what was opened inside
            self._isolates -= 1
            while self.opened[-1][1] < "\u2066":
                self.opened.pop()
            return self.opened.pop()[0]
        return -1


_HAS = {
    "number": lambda c: unicodedata.category(c) == "Nd",
    "letter": lambda c: unicodedata.category(c)[0] == "L" and not _REMOVABLE.match(c),
    "right to left": lambda c: unicodedata.bidirectional(c) in ("R", "AL") and unicodedata.category(c)[0] == "L",
    "latin": lambda c: "LATIN" in _words(c) and unicodedata.category(c)[0] == "L",
    "no spaces": lambda c: not _NO_SPACES.isdisjoint(_words(c)),
    "braille": lambda c: "\u2801" <= c <= "\u28ff",
    "shorthand": lambda c: "\U0001bc00" <= c <= "\U0001bc9f",
    "music": lambda c: "\U0001d100" <= c <= "\U0001d1ff" and not _REMOVABLE.match(c),
    "hieroglyph": lambda c: "EGYPTIAN" in _words(c)}


# ------------------------------------------------------------------------------------------------ the rules

def _selector_byte(c: str) -> int:
    """The byte a variation selector stands for in the usual way to hide data in them, or -1."""
    n = ord(c)
    return n - 0xFE00 if 0xFE00 <= n <= 0xFE0F else n - 0xE0100 + 16 if 0xE0100 <= n <= 0xE01EF else -1


def _selector(c: str, before: str, run: str) -> str:
    """"" for one in its normal place, ALSO for a possible one, else DATA. run: c and the selectors right behind it."""
    if c in "\ufe0e\ufe0f":
        return "" if _symbol(before) or before in _SIGNS else DATA
    if not before or _REMOVABLE.match(before) or run.strip(c):
        return DATA
    if "\ufe00" <= c <= "\ufe06" and "EGYPTIAN" in _words(before):          # turned signs
        return ALSO
    if c in "\ufe00\ufe01\ufe02":
        variant = not before.isascii() and unicodedata.category(before)[0] in "LNPS"
        return ALSO if variant or before == "0" or (before, c) == ("\u1031", "\ufe00") else DATA
    return ALSO if c >= "\U000e0100" and _ideograph(before) else DATA


def _explained(c: str, before: str, after: str, line: _Line) -> bool:
    """Whether the place gives a reason for a character that is listed under "also"."""
    if _joins(after) and (unicodedata.combining(before or " ") == 9 or c in "\u200b\u2060" and _joins(before)):
        return True                                            # it keeps two letters from being stacked or joined
    if c == "\u00ad" and before and after and _HAS["letter"](before) and _HAS["letter"](after):
        return True                                            # where a word may be divided
    if c in "\u200b\u2060\ufeff" and ((not before or before in _ENDS) and _word_sign(after) or (not after or after in _ENDS) and _word_sign(before)):
        return True                                            # left by page editors at the start or end of a line, beside a character that can be seen
    if c in "\u200b\u2060\u17b4\u17b5":
        return line.has("no spaces")
    if c in _MARKS:
        return line.right_to_left(before, after)
    if c in "\u2800\u3164\uffa0" and _word_sign(before) and _word_sign(after):
        return True                                            # a blank that keeps two words apart
    if c == "\u2800":
        return line.has("braille")
    if c in "\u115f\u1160":
        return _jamo(before) or _jamo(after)
    if c == "\u034f":
        return bool(after) and unicodedata.combining(after) != 0
    if "\U00013430" <= c <= "\U0001343f":
        return line.has("hieroglyph")
    if "\U0001bca0" <= c <= "\U0001bca3":
        return line.has("shorthand")
    if "\U0001d173" <= c <= "\U0001d17a":
        return line.has("music")
    return c in "\x0b\x85" or not _REMOVABLE.match(c)          # line ends of some systems; private use


def _joiner_run(text: str, i: int, end: int) -> tuple[str, int, bool]:
    """(kind or "", first position that belongs to the finding, explained) for the joiners text[i:end]."""
    before, after = text[i - 1:i], text[end:end + 1]
    base = text[i - 2:i - 1] if before in ("\ufe0e", "\ufe0f") and i > 1 else before
    script = _joins(before) or _joins(after)
    emoji = text[i] == "\u200d" and _symbol(base) and _symbol(after)
    if script or emoji:
        # the first one can be needed; the others change nothing, except in the one group of three that has a use
        if end - i == 1:
            return "", i, True
        pair = script and (end - i == 2 or text[i:end] == "\u200d\u200c\u200d")
        return (ALSO if pair else JOINERS), i + 1, True
    return (ALSO, i, False) if end - i == 1 else (JOINERS, i, False)


def _place(text: str) -> tuple[dict[int, str], dict[int, str], str]:
    """({position: kind} hidden, the same for "also", what the selectors spell together)."""
    hidden: dict[int, str] = {}
    also: dict[int, str] = {}
    unexplained: list[int] = []
    single: list[int] = []           # selectors that do not touch another one; a run is read on its own
    flags = {i for m in _FLAGS.finditer(text) for i in range(*m.span())} if "\U000e007f" in text else set()
    whole = _Line(text, 0, len(text))
    mixed = {i for m in _TOUCHING.finditer(text) if len(set(m[0])) > 1 for i in range(*m.span())}
    line, done = _Line(text, 0, -1), 0
    for m in _LOOK.finditer(text):
        i = m.start()
        if i < done or i in flags:
            continue
        c, before, after = text[i], text[i - 1] if i else "", text[i + 1:i + 2]
        if i >= line.end:
            start = max(text.rfind(b, max(line.end, 0), i) for b in "\n\r\u2028\u2029") + 1 or max(line.end, 0)
            stop = _BREAK.search(text, i)
            line = _Line(text, start, stop.start() if stop else len(text), whole)
        if c in _JOINER:
            done = i + 1
            while done < len(text) and text[done] in _JOINER:
                done += 1
            kind, first, explained = _joiner_run(text, i, done)
            if kind:
                (also if kind == ALSO else hidden).update(dict.fromkeys(range(first, done), kind))
            if not explained and kind == ALSO:
                unexplained.append(i)
        elif _selector_byte(c) >= 0:
            if c not in "\ufe0e\ufe0f" and not any(x and _selector_byte(x) >= 0 for x in (before, after)):
                single.append(i)
            # one typed twice still picks the form of a name; different ones in a row are data
            run = _SELECTORS.match(text, i)[0] if not before or _selector_byte(before) < 0 else c
            kind = _selector(c, before, run)
            if kind:
                (also if kind == ALSO else hidden)[i] = kind
        elif c >= "\U000e0000" and c <= "\U000e0fff":
            hidden[i] = TEXT
        elif hidden.get(line.closes(i, c)) == ORDER or c in "\u202d\u202e" or c in "\u2067\u202b" and not line.right_to_left(before, after):
            hidden[i] = ORDER
        elif "\u2061" <= c <= "\u2065" or "\u206a" <= c <= "\u206f" or "\ufff0" <= c <= "\ufffb":
            hidden[i] = DATA
        elif unicodedata.category(c) == "Cc" and c not in "\x0b\x85":
            hidden[i] = CONTROL
        elif c == "\ufeff" and i == 0 or "\u180b" <= c <= "\u180f" and "MONGOLIAN" in _words(before):
            continue
        else:
            also[i] = ALSO
            if i in mixed or not _explained(c, before, after, line):
                unexplained.append(i)
    if len(unexplained) >= MANY_FROM:
        for i in unexplained:
            del also[i]
            hidden[i] = MANY
    placed = [i for i in also if _selector_byte(text[i]) >= 0]
    spread = _spelled(text, single) if placed else ""
    if spread:
        for i in placed:
            del also[i]
            hidden[i] = DATA
    return hidden, also, spread


# ------------------------------------------------------------------------------------------------ what it says

def _as_text(data: bytes) -> str:
    """data as text, if it is text a person could read."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return ""
    return text if _READABLE.fullmatch(text) else ""


def _spelled(text: str, selectors: list[int]) -> str:
    """The readable stretches; bytes between them, such as those of a normal selector elsewhere in the text, do not matter."""
    said = bytes(_selector_byte(text[i]) for i in selectors).decode("utf-8", "replace")
    return " \u2026 ".join(s for s in _READABLE.findall(said) if len(s) >= READ_FROM and any(map(str.isalpha, s)))


def _runs(text: str, places: dict[int, str]) -> list[Finding]:
    """Neighbours of one kind as one finding, with what they say."""
    out: list[Finding] = []
    order = sorted(places)
    k = 0
    while k < len(order):
        start, kind = order[k], places[order[k]]
        end = start + 1
        k += 1
        while k < len(order) and order[k] == end and places[end] == kind:
            end += 1
            k += 1
        said, size = "", 0
        if kind == TEXT:
            said = "".join(chr(ord(c) - 0xE0000) for c in text[start:end] if "\U000e0020" <= c <= "\U000e007e")
        elif kind == DATA:
            data = bytes(b for c in text[start:end] if (b := _selector_byte(c)) >= 0)
            said = _as_text(data)
            size = 0 if said else len(data)
        out.append(Finding(start, end, kind, said, size))
    return out


def inspect_text(text: str) -> Report:
    hidden, also, spread = _place(text)
    return Report(_runs(text, hidden), _runs(text, also), spread)


# ------------------------------------------------------------------------------------------------ the copy

def clean_text(text: str, also: bool = False) -> str | None:
    """text without its hidden characters. also: without those that have normal uses too, except private use characters."""
    out = text
    for _ in range(PASSES):          # what is left out can bring others together
        hidden, more, _spread = _place(out)
        gone = sorted([*hidden, *(i for i in more if also and _REMOVABLE.match(out[i]))])
        if not gone:
            return out if _only_left_out(text, out) else None
        cuts = [-1, *gone, len(out)]
        out = "".join(out[a + 1:b] for a, b in zip(cuts, cuts[1:]))
    return None


def _only_left_out(text: str, copy: str) -> bool:
    """Whether copy is text without some characters, each of them on the fixed list."""
    k = 0
    for c in text:
        if k < len(copy) and copy[k] == c:
            k += 1
        elif not _REMOVABLE.match(c):
            return False
    return k == len(copy)


def turns(text: str, report: Report) -> bool:
    """Whether the characters that are always left out can set the order in which right-to-left writing in this text is read."""
    return (any(c in _MARKS or c in "\u202d\u202e" for f in report.hidden for c in text[f.start:f.end])
            and any(_HAS["right to left"](c) for c in set(text)))


def can_remove(c: str) -> bool:
    return _REMOVABLE.match(c) is not None


def line_numbers(text: str, positions: list[int]) -> list[int]:
    """The line, counted from 1, of each position."""
    ends = [m.end() for m in re.finditer("\r\n|[\n\r\u2028\u2029]", text)]
    return [bisect_right(ends, i) + 1 for i in positions]
