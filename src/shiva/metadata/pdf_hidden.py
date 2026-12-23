"""Find PDF text that a program reads and a person does not see. Reads only; never changes the file.

inspect_pdf(data) -> dict (JSON-ready):
  "pages":     number of pages in the file
  "found":     [{"page", "reason", "text", "boxes"}], boxes as fractions of the page (left, top, right, bottom)
  "faint":     like "found": very pale text, which a person can read only by looking closely
  "layers":    [{"page", "text"}] text layer of a scanned page; it cannot be compared with the picture
  "different": [{"page", "read", "drawn"}] /ActualText that replaces the drawn text by other text
  "redact":    pages with a redaction mark that was never applied
  "not_compared": [{"page", "what"}] places these checks do not reach; an empty "found" says nothing about them
  "no_copy":   error code when pdf_unhide refuses this kind of file (owner password, signature, XFA form), else ""

Method: each page is drawn as it is and once with all text switched off. A character whose place does not change is not
visible, whatever is around it; one that changes a little is faint. Annotations are drawn into the page first, so their text is tested in the same way. Text
that PDFium does not list (no font, no size) is counted from the content streams.

Not found:
- a font that shows one letter and reads as another
- the order of reading, and of letters inside /ActualText; punctuation and symbols changed by /ActualText
- text cut down to a thin strip, text made unreadable by a busy picture, faint text drawn as shapes or pictures
- blank glyphs with no more than four different letters
- hidden letters lying on the same visible letters, in any order, when they are whole visible words, four or more letters in
  a row from one, up to four letters on a page, or letters with a visible mark printed right beside them
- hidden text over a picture or shape of other words that look alike
- a second hidden print with the same character codes in another font: PDFium leaves it out
- anything a viewer draws differently from PDFium"""
from __future__ import annotations

import ctypes
import io
import re
import time
import unicodedata
from collections import Counter

import pikepdf

from . import PDF_PASSWORD, PDF_RESTRICTED, CleanError, Unsupported

SCALE = 2.0
MAX_PAGE_PIXELS = 8_000_000
VISIBLE = 24             # a character is seen when it changes a pixel by at least this much (0-255)
FAINT = 8                # below this it is hidden; from here to VISIBLE it is faint
INK = 28                 # contrast that counts as ink under a scanned page's text layer
TINY_PT = 2.0            # below this in both directions nobody reads it
SQUASHED = 0.1           # one direction shrunk to less than this share of the other
FLAT_PT = 0.1            # a glyph with less height or width than this has no shape
PIECE = 4                # letters in a row that count as a second print although they are only a part of a word
FEW = 4                  # so many different characters without a shape are taken for spaces
UNLISTED_PT = 0.5        # content-stream text below this size is not listed by PDFium
STUFFED = 5              # characters read from one drawn glyph; a ligature has up to 4
MAX_PAGES = 300
MAX_SECONDS = 90.0       # stays below the worker's time limit
MAX_GROUPS = 40          # extra renders per page for text printed over other text
MAX_CELL = 300           # characters looked at in one place of 12 x 12 pt
MAX_DEPTH = 12           # nested form objects
MAX_FORMS = 2000         # forms drawn on one page, each use counted
SAME_SHAPE = 0.6         # likeness of a character and the ink at its place (1 is identical)
SHOW = {"Tj", "TJ", "'", '"'}
MARK = "/ShivaMark"      # numbers the show operators in a scratch copy, see pdf_unhide


class _Char:
    __slots__ = ("u", "box", "obj", "why", "blank", "faint")

    def __init__(self, u, box=None, obj=None):
        self.u, self.box, self.obj, self.why, self.blank, self.faint = u, box, obj, None, False, False


def _addr(obj):
    return ctypes.cast(obj, ctypes.c_void_p).value if obj else None


# ------------------------------------------------------------------------------------------------ what the page shows

class _Page:
    def __init__(self, pdfium, page):
        from PIL import ImageChops
        self.C, self.page, self.chops = pdfium.raw, page, ImageChops
        w, h = page.get_size()
        self.scale = min(SCALE, (MAX_PAGE_PIXELS / max(w * h, 1.0)) ** 0.5)
        self.img = self.render()
        self.size = self.img.size
        self.notes: set[str] = set()

    def render(self):
        return self.page.render(scale=self.scale, may_draw_forms=False).to_pil().convert("RGB")

    def without(self, objs):
        """How much each pixel changes when these objects are switched off (largest of the three channels)."""
        for o in objs:
            self.C.FPDFPageObj_SetIsActive(o, False)
        try:
            other = self.render()
        finally:
            for o in objs:
                self.C.FPDFPageObj_SetIsActive(o, True)
        r, g, b = self.chops.difference(self.img, other).split()
        return self.chops.lighter(self.chops.lighter(r, g), b)

    def device(self, left, bottom, right, top):
        xs, ys = [], []
        for x, y in ((left, bottom), (right, top)):
            dx, dy = ctypes.c_int(), ctypes.c_int()
            self.C.FPDF_PageToDevice(self.page.raw, 0, 0, *self.size, 0, x, y, dx, dy)
            xs.append(dx.value)
            ys.append(dy.value)
        return min(xs), min(ys), max(xs), max(ys)

    def peak(self, change, box):
        """Largest change inside a character's box; the edge pixels of a larger box may belong to its neighbour."""
        x0, y0, x1, y1 = box
        ix, iy = (1 if x1 - x0 > 6 else -1), (1 if y1 - y0 > 6 else -1)
        area = (max(0, x0 + ix), max(0, y0 + iy), min(self.size[0], x1 - ix + 1), min(self.size[1], y1 - iy + 1))
        return change.crop(area).getextrema()[1] if area[0] < area[2] and area[1] < area[3] else 0

    def chars(self):
        C, tp = self.C, self.page.get_textpage()
        out = []
        high = 0
        for i in range(tp.count_chars()):
            code = C.FPDFText_GetUnicode(tp.raw, i)
            if 0xD800 <= code < 0xDC00:                  # first half of a character outside the basic plane
                high = code
                continue
            if 0xDC00 <= code < 0xE000 and high:
                code = 0x10000 + ((high - 0xD800) << 10) + code - 0xDC00
            high = 0
            u = chr(code) if 0 < code < 0x110000 and not 0xD800 <= code < 0xE000 else "\ufffd"
            if 0x2F00 <= ord(u) <= 0x2FDF:               # some fonts map common characters to radical code points
                u = unicodedata.normalize("NFKC", u)
            if C.FPDFText_IsGenerated(tp.raw, i) == 1 or u.isspace():
                out.append(_Char(u))
                continue
            tight = tp.get_charbox(i)
            ch = _Char(u, self.device(*tight), C.FPDFText_GetTextObject(tp.raw, i))
            left, bottom, right, top = tp.get_charbox(i, loose=True)
            ch.blank = min(tight[2] - tight[0], tight[3] - tight[1]) < FLAT_PT
            m = _matrix(C, tp, i)
            size = C.FPDFText_GetFontSize(tp.raw, i)
            sx, sy = size * (m.a ** 2 + m.b ** 2) ** .5, size * (m.c ** 2 + m.d ** 2) ** .5
            if max(right - left, top - bottom) < TINY_PT or min(sx, sy) < SQUASHED * max(sx, sy) and min(sx, sy) < TINY_PT:
                ch.why, ch.blank = "tiny", False
            elif ch.box[2] <= 0 or ch.box[3] <= 0 or ch.box[0] >= self.size[0] or ch.box[1] >= self.size[1]:
                ch.why = "outside"
            if not ch.obj:
                self.notes.add("text without an object")
            out.append(ch)
        return out


def _matrix(C, tp, i):
    m = C.FS_MATRIX()
    C.FPDFText_GetMatrix(tp.raw, i, m)
    return m


def _overlap(a, b):
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return w * h / max(1, (a[2] - a[0]) * (a[3] - a[1])) if w > 0 and h > 0 else 0.0


def _stacked(pg: _Page, chars):
    """[(character, the same letter printed again at its place)] for characters that touch text of another object."""
    grid: dict = {}
    for c in chars:
        for cell in _cells(c.box):
            grid.setdefault(cell, []).append(c)
    if any(len(cell) > MAX_CELL for cell in grid.values()):
        pg.notes.add("too much text on top of other text")
    out = []
    for c in chars:
        near = [o for cell in _cells(c.box) for o in grid[cell][:MAX_CELL]
                if _addr(o.obj) != _addr(c.obj) and _overlap(_wide(c.box), o.box) > 0]
        if near:
            out.append((c, [o for o in near if o.u == c.u and _overlap(c.box, o.box) > .3]))
    return out


def _wide(box):
    return box[0] - 1, box[1] - 1, box[2] + 1, box[3] + 1


def _cells(box):
    return [(x, y) for x in range(box[0] // 24, box[2] // 24 + 1) for y in range(box[1] // 24, box[3] // 24 + 1)]


def _groups(chars):
    """Text objects in groups whose members do not touch, so one render tests a whole group."""
    objs: dict = {}
    for c in chars:
        objs.setdefault(_addr(c.obj), []).append(c)
    groups: list = []
    for members in objs.values():
        box = (min(c.box[0] for c in members) - 3, min(c.box[1] for c in members) - 3,
               max(c.box[2] for c in members) + 3, max(c.box[3] for c in members) + 3)
        for g in groups:
            if not any(_overlap(box, b) > 0 for b in g[0]):
                break
        else:
            g = ([], [])
            groups.append(g)
        g[0].append(box)
        g[1].extend(members)
    return [g[1] for g in groups]


def _mark_hidden(pg: _Page, chars):
    C = pg.C
    live = [c for c in chars if c.box and not c.why and c.obj and not c.blank]
    if not live:
        return
    # every text object, also those PDFium does not list (it leaves out text that is printed twice)
    change = pg.without([o.raw for o in pg.page.get_objects(max_depth=MAX_DEPTH) if o.type == C.FPDF_PAGEOBJ_TEXT])
    for c in live:
        peak = pg.peak(change, c.box)
        c.faint = FAINT <= peak < VISIBLE
        if peak < VISIBLE:
            c.why = "?"
            if C.FPDFTextObj_GetTextRenderMode(c.obj) >= 4 and _contrast(pg.img, c.box) >= INK:
                c.why = "mask"                           # its letters may show as the edge of a picture
                pg.notes.add("text used as a mask")
    stacked = _stacked(pg, [c for c in live if not c.why])
    again = {id(c): twins for c, twins in stacked}
    groups = _groups([c for c, _twins in stacked])
    if len(groups) > MAX_GROUPS:
        pg.notes.add("too much text on top of other text")
    for g in groups[:MAX_GROUPS]:
        change = pg.without(list({_addr(c.obj): c.obj for c in g}.values()))
        for c in g:
            peak = pg.peak(change, c.box)
            if peak < VISIBLE and not any(o.why for o in again[id(c)]):       # of two equal prints one stays the visible one
                c.why, c.faint = "?", FAINT <= peak
    unexplained = [c for c in live if c.why == "?"]
    if unexplained:
        _explain(pg, unexplained)


def _explain(pg: _Page, chars):
    """Covered: the text appears once pictures and shapes are gone."""
    C = pg.C
    others = [o.raw for o in pg.page.get_objects(max_depth=MAX_DEPTH) if o.type not in (C.FPDF_PAGEOBJ_TEXT, C.FPDF_PAGEOBJ_FORM)]
    for o in others:
        C.FPDFPageObj_SetIsActive(o, False)
    bare = pg.render()
    for o in others:
        C.FPDFPageObj_SetIsActive(o, True)
    for c in chars:
        if C.FPDFTextObj_GetTextRenderMode(c.obj) in (3, 7):
            c.why = "invisible"
        else:
            c.why = "covered" if _contrast(bare, c.box) >= INK else "same color"


def _compare_shapes(pg: _Page, chars, listed):
    """Letters drawn a second time are seen, though the text itself is not: compare the ink of shapes, pictures and text that
    PDFium does not list (the same words printed again on top) with the hidden text drawn alone in black. Last test of a page: it changes the colors of the open copy."""
    C = pg.C
    objs: dict = {}
    for c in chars:
        objs.setdefault(_addr(c.obj), []).append(c)
    text = [o.raw for o in pg.page.get_objects(max_depth=MAX_DEPTH) if o.type == C.FPDF_PAGEOBJ_TEXT and _addr(o.raw) in listed]
    for o in text:
        C.FPDFPageObj_SetIsActive(o, False)
    seen = pg.render().convert("L")
    for o in text:
        C.FPDFPageObj_SetIsActive(o, True)
    for o in pg.page.get_objects(max_depth=MAX_DEPTH):
        if o.type == C.FPDF_PAGEOBJ_FORM:
            continue
        if _addr(o.raw) in objs:
            C.FPDFPageObj_SetFillColor(o.raw, 0, 0, 0, 255)
            if C.FPDFTextObj_GetTextRenderMode(o.raw) != 0:
                C.FPDFTextObj_SetTextRenderMode(o.raw, 0)
        else:
            C.FPDFPageObj_SetIsActive(o.raw, False)
    alone, real = pg.render().convert("L"), pg.img.convert("L")
    for members in objs.values():
        like = []
        for c in members:
            x0, y0, x1, y1 = _wide(c.box)
            area = (max(0, x0), max(0, y0), min(alone.width, x1), min(alone.height, y1))
            if area[0] >= area[2] or area[1] >= area[3]:
                continue
            ink = alone.crop(area)
            if all(min(b - a for a, b in (ink.getextrema(), x.getextrema())) >= VISIBLE and _likeness(ink, x) >= SAME_SHAPE
                   for x in (seen.crop(area), real.crop(area))):          # on the real page too: a cover may be text itself
                like.append(c)
        # Single letters can look like a line or a stripe by chance, so most of the text has to match.
        if len(like) >= .6 * len(members):
            for c in like:
                c.why = None
            for before, c, after in zip(members, members[1:], members[2:]):
                if c.why and not before.why and not after.why:       # one letter between two that match
                    c.why = None


def _printed_again(chars):
    """Hidden letters with the same visible letters at their place (bold or shadow by a second print) hide nothing. They must
    follow each other in both texts: single letters picked from a paragraph could spell another text."""
    grid: dict = {}
    shown = [c for c in chars if c.box and not c.why and not c.blank]
    for n, c in enumerate(shown):
        for cell in _cells(c.box):
            grid.setdefault((c.u, cell), []).append((n, c))
    hidden = [c for c in chars if c.box and c.why in ("invisible", "covered", "same color")]
    places = [{n for cell in _cells(c.box) for n, o in grid.get((c.u, cell), [])[:MAX_CELL] if _overlap(c.box, o.box) > .3}
              for c in hidden]
    line = [c for c in chars if c.box]
    order = {id(c): n for n, c in enumerate(line)}
    gaps, n = {}, 0                                      # spaces and line ends before each character
    for c in chars:
        n += c.box is None
        gaps[id(c)] = n

    def follows(i):
        """Hidden letter i + 1 comes right after hidden letter i, or only the visible print of one of them is between."""
        a, b = order[id(hidden[i])], order[id(hidden[i + 1])]
        return b - a == 1 or b - a == 2 and any(shown[n] is line[a + 1] for n in places[i] | places[i + 1])

    def whole(first, last):
        """A complete word or line of the visible text: a space, a line end or nothing before and after it."""
        return (not first or gaps[id(shown[first])] > gaps[id(shown[first - 1])]) and \
            (last + 1 == len(shown) or gaps[id(shown[last + 1])] > gaps[id(shown[last])])

    def joined(c, step):
        """Continues a visible word on this side: a page cut into strips prints the letters on the seam twice."""
        n = order[id(c)] + step
        o = line[n] if 0 <= n < len(line) else None
        if o is None or o.why or gaps[id(o)] != gaps[id(c)]:
            return False
        h = max(c.box[3] - c.box[1], o.box[3] - o.box[1])
        space = o.box[0] - c.box[2] if step > 0 else c.box[0] - o.box[2]
        return abs(c.box[3] - o.box[3]) < h / 2 and abs(space) < h / 2

    single, i = [], 0
    while i < len(hidden):
        ends, j = {n: n for n in places[i]}, i           # last visible letter so far -> first one
        while ends and j + 1 < len(hidden) and follows(j) and (more := {n: ends[n - 1] for n in places[j + 1] if n - 1 in ends}):
            ends, j = more, j + 1
        if ends and (j - i + 1 >= PIECE or joined(hidden[i], -1) or joined(hidden[j], 1) or any(whole(first, last) for last, first in ends.items())):
            for c in hidden[i:j + 1]:
                c.why = None
        elif ends:
            single += hidden[i:j + 1]
        i = j + 1
    if len(single) <= FEW:
        for c in single:
            c.why = None


def _likeness(a, b):
    """Correlation of two grey pictures of the same size, without sign: dark on light equals light on dark."""
    if a.width * a.height > 40_000:
        a, b = a.resize((200, 200)), b.resize((200, 200))
    x, y = a.tobytes(), b.tobytes()
    n, mx, my = len(x), sum(x) / len(x), sum(y) / len(y)
    vx, vy = sum(v * v for v in x) / n - mx * mx, sum(v * v for v in y) / n - my * my
    if vx < 1 or vy < 1:
        return 0.0
    return abs(sum(p * q for p, q in zip(x, y)) / n - mx * my) / (vx * vy) ** .5


def _contrast(img, box):
    area = (max(0, box[0]), max(0, box[1]), min(img.width, box[2] + 1), min(img.height, box[3] + 1))
    if area[0] >= area[2] or area[1] >= area[3]:
        return 0
    return max(hi - lo for lo, hi in img.crop(area).getextrema())


def _meaning(u):
    """False for characters that carry no text: control, private use, unassigned, invisible formatting."""
    return u != "\ufffd" and unicodedata.category(u) not in ("Cc", "Co", "Cn", "Cs", "Cf")


def _says(text):
    """At least one letter or digit: a lone bracket, comma or accent says nothing."""
    return any(unicodedata.category(c) in ("Lu", "Ll", "Lt", "Lo", "Nd", "Nl", "No") for c in text)


def _special(chars):
    """Text without a glyph of its own: blank glyphs, tag characters, many characters read from one glyph."""
    blank = [c for c in chars if c.box and c.blank and c.why not in ("tiny", "outside") and _meaning(c.u)]
    few = len({c.u for c in blank if _says(c.u)}) <= FEW              # fonts use a few stray values as spaces
    for c in blank:
        c.why = None if few else c.why or "no shape"
    for c in chars:
        if 0xE0020 <= ord(c.u) <= 0xE007E:
            c.why, c.u = "no shape", chr(ord(c.u) - 0xE0000)
            c.box = c.box or (0, 0, 0, 0)
    run: list = []
    for c in [*[c for c in chars if c.box], _Char("", (-1, -1, -1, -1))]:
        if run and (c.box != run[0].box or _addr(c.obj) != _addr(run[0].obj)):
            if len(run) >= STUFFED and run[0].box[2] > run[0].box[0]:
                for r in run:
                    r.why = r.why or "no shape"
            run = []
        run.append(c)


def _is_scan(pg: _Page):
    C, best = pg.C, 0.0
    for o in pg.page.get_objects(max_depth=MAX_DEPTH):
        if o.type == C.FPDF_PAGEOBJ_IMAGE:
            best = max(best, _overlap((0, 0, *pg.size), pg.device(*o.get_bounds())))
    return best >= .7


def _split_layer(pg: _Page, chars):
    """Take the text layer of a scanned page out of the findings: nearly all text hidden, each character over ink."""
    real = [c for c in chars if c.box and _meaning(c.u) and not c.blank]
    hidden = [c for c in real if c.why in ("invisible", "covered", "same color")]
    if not hidden or len(hidden) < .9 * len(real) or not _is_scan(pg):
        return ""
    inked = [c for c in hidden if _contrast(pg.img, _tall(c.box)) >= INK]
    if len(inked) < .9 * len(hidden):
        return ""
    for c in inked:
        c.why = "layer"
    return " ".join("".join(c.u for c in chars if c.why == "layer" or c.box is None).split())


def _tall(box):
    """Half a line more above and below: recognised text is often placed a little beside its ink."""
    d = (box[3] - box[1]) // 2 + 2
    return box[0] - 2, box[1] - d, box[2] + 2, box[3] + d


def _runs(chars, size):
    """Hidden characters joined to texts. A visible label printed on top does not split a text."""
    out: list = []
    run, gap, broken = None, "", False
    for c in chars:
        if c.box is None:
            gap += " "
            continue
        if not c.why or c.why in ("mask", "layer"):
            broken = True
            continue
        if not _meaning(c.u):
            continue
        near = False
        if run and run[0] == c.why:
            last = run[2][-1]
            h = max(last[3] - last[1], c.box[3] - c.box[1], 6)
            near = abs(last[3] - c.box[3]) < h and -h < c.box[0] - last[2] < h
        if not run or run[0] != c.why or (broken and not near):
            run, gap = [c.why, "", []], ""
            out.append(run)
        run[1] += ("" if broken else gap) + c.u
        run[2].append(c.box)
        gap, broken = "", False
    w, h = size
    return [{"reason": why, "text": " ".join(t.split()), "boxes": [[x0 / w, y0 / h, x1 / w, y1 / h] for x0, y0, x1, y1 in _lines(b)]}
            for why, t, b in out if _says(t)]


def _lines(boxes):
    """One box per line of text instead of one per character."""
    out: list = []
    for b in boxes:
        if out and abs(out[-1][3] - b[3]) < 12 and -12 < b[0] - out[-1][2] < 24:
            o = out[-1]
            out[-1] = (min(o[0], b[0]), min(o[1], b[1]), max(o[2], b[2]), max(o[3], b[3]))
        else:
            out.append(b)
    return out


# ------------------------------------------------------------------------------------------------ what the file holds

def _mul(m, n):
    return (m[0] * n[0] + m[1] * n[2], m[0] * n[1] + m[1] * n[3], m[2] * n[0] + m[3] * n[2],
            m[2] * n[1] + m[3] * n[3], m[4] * n[0] + m[5] * n[2] + n[4], m[4] * n[1] + m[5] * n[3] + n[5])


_ONE = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _shown(ins):
    """Bytes a show operator draws, or None."""
    if str(ins.operator) not in SHOW or not len(ins.operands):
        return None
    a = ins.operands[-1]
    parts = a if isinstance(a, pikepdf.Array) else [a]
    return b"".join(bytes(x) for x in parts if isinstance(x, pikepdf.String)) or None


def _entry(res, kind, name):
    try:
        return res[kind][str(name)]
    except (KeyError, TypeError, ValueError):
        return None


class _TooMuch(Exception):
    """The page uses more forms than are worth following."""


class _File:
    """One pass over the content streams of a page: text PDFium does not list, and places the page text does not reach."""

    def __init__(self):
        self.unlisted: list[bytes] = []
        self.unlisted_marks: set[int] = set()
        self.mark = 0
        self.drawn: set = set()                          # forms that show on the page
        self.forms = 0
        self.notes: set[str] = set()
        self.actual = False
        self.has_text: dict = {}

    def draws_text(self, stream):
        """Also in the forms it uses. True when it cannot be read."""
        key = stream.objgen
        if key not in self.has_text:
            self.has_text[key] = False                   # ends a loop of forms that use each other
            try:
                self.has_text[key] = any(_shown(i) for i in pikepdf.parse_content_stream(stream)) \
                    or any(self.draws_text(x) for x in _own_forms(stream))
            except (pikepdf.PdfError, RecursionError):
                self.has_text[key] = True
        return self.has_text[key]

    def walk(self, stream, res, ctm=_ONE, depth=0, above=()):
        self.forms += 1
        if self.forms > MAX_FORMS:
            raise _TooMuch
        try:
            instructions = pikepdf.parse_content_stream(stream)
        except (pikepdf.PdfError, TypeError):
            self.notes.add("unreadable content")
            return
        if isinstance(res, pikepdf.Dictionary):
            for font in _values(res, "/Font"):
                if font.get("/Subtype") == pikepdf.Name.Type3 and any(
                        self.draws_text(g) for g in _values(font, "/CharProcs") if isinstance(g, pikepdf.Stream)):
                    self.notes.add("text inside a font")
            for pat in _values(res, "/Pattern"):
                if isinstance(pat, pikepdf.Stream) and self.draws_text(pat):
                    self.notes.add("text inside a pattern")
        font, size, tz, tm = None, 0.0, 1.0, _ONE
        stack: list = []
        for ins in instructions:
            op, a = str(ins.operator), ins.operands
            try:
                if op == "q":
                    stack.append((ctm, font, size, tz))
                elif op == "Q" and stack:
                    ctm, font, size, tz = stack.pop()
                elif op == "cm":
                    ctm = _mul(tuple(float(x) for x in a), ctm)
                elif op == "BT":
                    tm = _ONE
                elif op == "Tm":
                    tm = tuple(float(x) for x in a)
                elif op == "Tz":
                    tz = float(a[0]) / 100
                elif op == "Tf":
                    font, size = _entry(res, "/Font", a[0]), float(a[1])
                elif op == "gs":
                    gs = _entry(res, "/ExtGState", a[0])
                    if gs is not None and "/Font" in gs:
                        font, size = gs["/Font"][0], float(gs["/Font"][1])
                elif op == "BDC" and len(a) > 1:
                    props = a[1] if isinstance(a[1], pikepdf.Dictionary) else _entry(res, "/Properties", a[1])
                    self.actual |= props is not None and "/ActualText" in props
                    if str(a[0]) == MARK and isinstance(n := props.get("/N"), int):
                        self.mark = n
                elif op == "Do":
                    x = _entry(res, "/XObject", a[0])
                    if isinstance(x, pikepdf.Stream) and x.get("/Subtype") == pikepdf.Name.Form:
                        if depth >= MAX_DEPTH or x.objgen in above:
                            self.notes.add("forms nested too deep")
                        else:
                            self.drawn.add(x.objgen)
                            m = tuple(float(v) for v in x.get("/Matrix", _ONE))
                            self.walk(x, x.get("/Resources", res), _mul(m, ctm), depth + 1, (*above, x.objgen))
                elif (data := _shown(ins)) is not None:
                    m = _mul(tm, ctm)
                    sx, sy = abs(size * tz) * (m[0] ** 2 + m[1] ** 2) ** .5, abs(size) * (m[2] ** 2 + m[3] ** 2) ** .5
                    if font is not None and font.get("/Subtype") == pikepdf.Name.Type3:      # its own matrix sets the size
                        sx, sy = (UNLISTED_PT, UNLISTED_PT) if sx and sy else (0, 0)
                    if font is None or min(sx, sy) < UNLISTED_PT:
                        self.unlisted.append(data)
                        self.unlisted_marks.add(self.mark)
            except (ValueError, TypeError, IndexError, KeyError, AttributeError):
                self.notes.add("unreadable content")


def _own_forms(stream):
    return [x for x in _values(stream.get("/Resources"), "/XObject")
            if isinstance(x, pikepdf.Stream) and x.get("/Subtype") == pikepdf.Name.Form]


def _values(d, key):
    if not isinstance(d, pikepdf.Dictionary):
        return []
    sub = d.get(key)
    return [v for v in (sub[k] for k in sub.keys()) if isinstance(v, (pikepdf.Dictionary, pikepdf.Stream))] \
        if isinstance(sub, pikepdf.Dictionary) else []


def _appearance(annot):
    n = annot.get("/AP", {}).get("/N") if isinstance(annot.get("/AP"), pikepdf.Dictionary) else None
    if isinstance(n, pikepdf.Dictionary):                # one stream per state
        n = n.get(str(annot.get("/AS", "/Off")))
    return n if isinstance(n, pikepdf.Stream) else None


def _look_into(page) -> tuple[_File, bool]:
    f, redact = _File(), False
    f.walk(page.obj, page.resources)
    annots = page.obj.get("/Annots")
    for annot in annots if isinstance(annots, pikepdf.Array) else []:
        if not isinstance(annot, pikepdf.Dictionary):
            continue
        kind = annot.get("/Subtype")
        redact |= kind == pikepdf.Name.Redact
        if kind == pikepdf.Name.Popup:
            continue
        if kind not in (pikepdf.Name.Link, pikepdf.Name.Widget) and _says(str(annot.get("/Contents", ""))):
            f.notes.add("text of a comment")
        ap = _appearance(annot)
        if ap is None:
            if kind == pikepdf.Name.Widget and "/V" in annot and _says(str(annot["/V"])):
                f.notes.add("text in a hidden comment or form field")
            continue
        try:
            flags = int(annot.get("/F", 0))
        except (TypeError, ValueError):
            flags = 2
        if flags & (1 | 2 | 32):                         # Invisible, Hidden, NoView: not drawn into the page
            if f.draws_text(ap):
                f.notes.add("text in a hidden comment or form field")
        before = set(f.drawn)
        f.walk(ap, ap.get("/Resources", page.resources), depth=1)
        f.drawn = before if flags & (1 | 2 | 32) else f.drawn | {ap.objgen}
    return f, bool(redact)


def _strip_actual(pdf):
    """Remove inline /ActualText, also in forms and in the appearance of comments, so that the drawn text is read."""
    seen: set = set()
    for page in pdf.pages:
        annots = page.obj.get("/Annots")
        todo = [page.obj, *(ap for x in (annots if isinstance(annots, pikepdf.Array) else [])
                            if isinstance(x, pikepdf.Dictionary) and (ap := _appearance(x)) is not None)]
        while todo:
            holder = todo.pop()
            if isinstance(holder, pikepdf.Stream):
                if holder.objgen in seen:
                    continue
                seen.add(holder.objgen)
            res = page.resources if holder is page.obj else holder.get("/Resources")
            todo += [x for x in _values(res, "/XObject") if isinstance(x, pikepdf.Stream) and x.get("/Subtype") == pikepdf.Name.Form]
            for props in _values(res, "/Properties"):
                if "/ActualText" in props:
                    del props["/ActualText"]
            changed, out = False, []
            for ins in pikepdf.parse_content_stream(holder):
                a = ins.operands
                if str(ins.operator) == "BDC" and len(a) > 1 and isinstance(a[1], pikepdf.Dictionary) and "/ActualText" in a[1]:
                    d = pikepdf.Dictionary({k: v for k, v in a[1].items() if k != "/ActualText"})
                    ins, changed = pikepdf.ContentStreamInstruction([a[0], d], ins.operator), True
                out.append(ins)
            if changed:
                data = pikepdf.unparse_content_stream(out)
                if isinstance(holder, pikepdf.Stream):
                    holder.write(data)
                else:
                    holder.Contents = pdf.make_stream(data)


def _letters(text):
    """Letters without case and order, numbers as a whole: small capitals and columns are ordinary uses of /ActualText."""
    text = re.sub("[\u2010-\u2015\u2212]", "-", unicodedata.normalize("NFKC", text).casefold())
    return Counter(re.findall(r"-?\d+(?:[.,]\d+)*", text)) + Counter(c for c in text if c.isalpha() or c == "%" or unicodedata.category(c) == "Sc")


def _replaced(read, drawn):
    """True: /ActualText says something else than the page. None: the drawn text has no readable value to compare."""
    a, b = _letters(read), _letters(drawn)
    if a == b:
        return False
    # radical code points (U+2E80 to U+2EFF) stand for whole characters in some fonts and have no standard mapping
    unreadable = sum(1 for c in drawn if not c.isspace() and (not _meaning(c) or "\u2e80" <= c <= "\u2eff"))
    return None if not b - a and unreadable >= sum((a - b).values()) else True


# ------------------------------------------------------------------------------------------------ the whole file

def inspect_pdf(data: bytes) -> dict:
    out = _inspect(data, time.monotonic() + MAX_SECONDS)
    out["no_copy"] = _no_copy(data)
    return out


def _no_copy(data: bytes) -> str:
    """Why pdf_unhide refuses this kind of file whatever is found in it: an error code, or ""."""
    from .pdf import _check_supported, _walk
    try:
        with pikepdf.open(io.BytesIO(data)) as pdf:
            if pdf.is_encrypted:
                return PDF_RESTRICTED
            _check_supported(pdf, _walk(pdf))
    except Unsupported as e:
        return e.code or ""
    except (pikepdf.PdfError, RuntimeError, OSError, ValueError, TypeError, KeyError, AttributeError):
        pass                                             # a damaged file: the attempt to make a copy says so
    return ""


def _inspect(data: bytes, end: float, each=None, only=None) -> dict:
    """each(page index, _Page, characters, _File, anything found) is called for every page while its objects are still open.
    only: page indexes to look at; the answer says nothing about the others."""
    from .pdf_flatten import _pdfium
    pdfium = _pdfium()
    out: dict = {"pages": 0, "found": [], "faint": [], "layers": [], "different": [], "redact": [], "not_compared": []}
    try:
        pdf = pikepdf.open(io.BytesIO(data))
        doc = pdfium.PdfDocument(data)
    except pikepdf.PasswordError as e:
        raise CleanError("The PDF needs a password to be opened", code=PDF_PASSWORD) from e
    except (pikepdf.PdfError, pdfium.PdfiumError) as e:
        raise CleanError("The PDF could not be opened; it may be damaged") from e
    original = None
    try:
        total = out["pages"] = len(doc)
        if len(pdf.pages) != total:
            raise CleanError("The PDF is damaged: its pages could not be counted")
        looked = {}
        for i in range(min(total, MAX_PAGES)):
            if only is not None and i not in only:
                continue
            if time.monotonic() > end:
                break
            try:
                looked[i] = _look_into(pdf.pages[i])
            except (_TooMuch, RecursionError, pikepdf.PdfError, ValueError, TypeError, KeyError, AttributeError):
                continue                                 # named below as not checked
        if any(f.actual for f, _r in looked.values()):
            try:
                _strip_actual(pdf)
                buf = io.BytesIO()
                pdf.save(buf)
                original, doc = doc, pdfium.PdfDocument(buf.getvalue())
            except (pikepdf.PdfError, pdfium.PdfiumError, RecursionError, ValueError, TypeError, KeyError, AttributeError):
                for i, (f, _r) in looked.items():
                    if f.actual:
                        out["not_compared"].append({"page": i + 1, "what": "replacement text"})
        for i in range(total):
            if only is not None and i not in only:
                continue
            if i not in looked or time.monotonic() > end:
                out["not_compared"].append({"page": i + 1, "what": "page not checked"})
                continue
            _inspect_page(pdfium, doc, original, i, *looked[i], out, each)
    except pdfium.PdfiumError as e:
        raise CleanError("The PDF could not be drawn for the check") from e
    finally:
        pdf.close()
        doc.close()
        if original:
            original.close()
    return out


def _flat_page(C, doc, i, f: _File):
    """The page with its comments and form fields drawn into it."""
    page = doc[i]
    if C.FPDFPage_GetAnnotCount(page.raw) > 0:
        if C.FPDFPage_Flatten(page.raw, C.FLAT_NORMALDISPLAY) == C.FLATTEN_FAIL:
            f.notes.add("comments and form fields")
        page.close()
        page = doc[i]
    return page


def _inspect_page(pdfium, doc, original, i, f: _File, redact, out, each=None):
    page = _flat_page(pdfium.raw, doc, i, f)
    if original and f.actual:
        before = _flat_page(pdfium.raw, original, i, f)
        read, drawn = before.get_textpage().get_text_range(), page.get_textpage().get_text_range()
        before.close()
        replaced = _replaced(read, drawn)
        if replaced:
            out["different"].append({"page": i + 1, "read": read, "drawn": drawn})
        elif replaced is None:
            f.notes.add("replacement text")
    pg = _Page(pdfium, page)
    chars = pg.chars()
    _mark_hidden(pg, chars)
    _special(chars)
    layer = _split_layer(pg, chars)
    rest = [c for c in chars if c.obj and c.why in ("invisible", "covered", "same color")]
    if rest:
        _compare_shapes(pg, rest, {_addr(c.obj) for c in chars if c.obj})
    _printed_again(chars)
    for c in chars:
        if c.faint and c.why in ("covered", "same color", "invisible"):
            c.why = "faint"
    found = _runs(chars, pg.size)
    out["faint"] += [{"page": i + 1, **x} for x in found if x["reason"] == "faint"]
    found = [x for x in found if x["reason"] != "faint"]
    if layer:                                            # a few stray characters beside the ink belong to the layer
        stray = [x for x in found if x["reason"] in ("invisible", "covered", "same color") and len(x["text"]) <= 3]
        found = [x for x in found if x not in stray]
        layer = " ".join([layer, *(x["text"] for x in stray)])
    over = [c.box for c in chars if c.box and not c.why and not c.blank]                # visible text
    lone = [x for x in found if len(x["text"]) == 1 and x["text"].isalpha() and not "\u2e80" <= x["text"] <= "\U0003ffff"
            and not any(_overlap([v * n for v, n in zip(b, pg.size * 2)], o) > .1 for b in x["boxes"] for o in over)]
    if len(lone) <= 2:                                   # one letter says nothing; many could spell a text
        found = [x for x in found if x not in lone]
    listed = "".join(x["text"] for x in found if x["reason"] == "tiny").replace(" ", "")
    codes = set()
    for data in f.unlisted:
        text = data.decode("latin-1")
        if not text.isprintable():
            codes.add(data)
        elif _says(text) and text.replace(" ", "") not in listed:
            found.append({"reason": "tiny", "text": text.strip(), "boxes": []})
    if len(codes) > 2 or any(len(c) > 8 for c in codes):  # character codes of a font; one or two are its spaces
        found.append({"reason": "tiny", "text": "", "boxes": []})
    out["found"] += [{"page": i + 1, **x} for x in found]
    if layer:
        out["layers"].append({"page": i + 1, "text": layer})
    if redact:
        out["redact"].append(i + 1)
    out["not_compared"] += [{"page": i + 1, "what": w} for w in sorted(f.notes | pg.notes)]
    if each:
        each(i, pg, chars, f, bool(found or layer))
    page.close()
