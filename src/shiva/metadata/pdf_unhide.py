"""Copy of a PDF without the text that pdf_hidden finds, checked again before it is returned.

remove_hidden(data, faint=False) -> (new file, report); raises CleanError when no copy can be vouched for.
  "outcome":  "checked", or "partly checked" when "not_compared" or "not_searched" is not empty, or when a longer removed
              text still occurs outside the pages in another place than a bookmark title
  "removed":  number of texts that programs can no longer read (a text layer of a scanned page counts as one)
  "replaced": [{"page", "read", "drawn"}] pages whose /ActualText said something else than the page; it is gone too
  "pictures": pages that became a picture, because their hidden text could not be taken out alone; links, form fields and
              comments there are lost
  "traces":   pages among these where specks or edges of the text were visible and are still part of the picture
  "also_in":  [{"text", "where"}] removed text that still occurs outside the pages
  "not_searched": places outside the pages that cannot be searched for removed text
  "faint", "redact", "not_compared": as in pdf_hidden, for the copy; for pages that became a picture, for the original

Method: every show operator gets a number in a scratch copy, so that a character found by pdf_hidden leads back to its
operator. Only those operators are taken out. The copy must have no finding, the same visible characters at the same
places, and the same pixels as the original drawn with the hidden text switched off.
A page that becomes a picture may differ from that by less than FAINT levels (VISIBLE with faint=True).

Left in the copy: the empty space, which can show how long a text was, and embedded fonts, which list the characters used."""
from __future__ import annotations

import copy
import ctypes
import hashlib
import io
import itertools
import re
import time
import unicodedata
import warnings
import zlib
from collections import Counter

import pikepdf

from . import PDF_ELSEWHERE, PDF_PASSWORD, PDF_RESTRICTED, PDF_SLOW, CleanError, Unsupported
from .pdf import _ins, _show_repl, clean_pdf
from .pdf_hidden import (FAINT, MARK, MAX_DEPTH, MAX_PAGES, VISIBLE, _addr, _appearance, _entry, _flat_page, _File, _inspect, _look_into, _own_forms, _Page,
                         _meaning, _replaced, _says, _shown, _strip_actual, _TooMuch, _values)

MAX_SECONDS = 240.0      # for everything; stays below the time limit of the caller
MAX_ROUNDS = 6           # text printed twice is listed once, so its second print is only found when the first is gone
PICTURE_SCALE = 200 / 72
MIN_PICTURE_SCALE = 150 / 72
MAX_PICTURE_PIXELS = 36_000_000    # A0 at 150 dpi
SHORT = 4                # a shorter text occurs elsewhere by chance
PIECE, PIECE_CJK = 12, 6  # removed text is searched for in pieces of this length: it may be cut or joined differently elsewhere
MAX_STREAMS = 500        # drawings outside the pages that are read for removed text
MAX_SEARCH = 30_000_000  # characters outside the pages that are searched
METADATA = {"info", "xmp", "thumbnails", "pieceinfo", "structure_text", "doc_id"}
NEW_LINE = {"BT", "ET", "Td", "TD", "Tm", "T*", "'", '"'}
TOO_LONG = "No copy was made: the file takes too long to check"
_FAILS = (pikepdf.PdfError, RecursionError, ValueError, TypeError, KeyError, AttributeError, IndexError, _TooMuch)


class _Look:
    """What one page holds. Objects are named by their place in the page's object list, which is the same in every open copy."""

    def __init__(self):
        self.off: set[int] = set()        # objects with nothing but hidden text
        self.half: dict = {}              # object -> its operator; hidden and visible characters in one
        self.boxes: dict = {}             # object -> boxes of its hidden characters
        self.ink: set[int] = set()        # text without a glyph of its own: visible ink may be all there is
        self.tiny: set[int] = set()       # objects with tiny characters, which may show as specks
        self.marks: set[int] = set()      # operators to take out
        self.picture = False
        self.traces = False               # hidden text that shows a little is still part of the picture
        self.hid: set = set()             # hidden: (character, box)
        self.chars: Counter = Counter()   # what stays: (character, box)
        self.text = ""                    # the visible text
        self.pixels = ""
        self.size = (0, 0)
        self.words = ""                   # all text as PDFium reads it
        self.img = b""                    # the pixels, for a half hidden page that becomes a picture


def _number(C, obj):
    n = ctypes.c_int()
    for k in reversed(range(C.FPDFPageObj_CountMarks(obj))):                     # the innermost one is ours
        if C.FPDFPageObjMark_GetParamIntValue(C.FPDFPageObj_GetMark(obj, k), b"N", n):
            return n.value
    return 0


def _objects(page):
    return list(page.get_objects(max_depth=MAX_DEPTH))


def _words(chars):
    return "".join(c.u for c in chars if c.box)


def _digest(img):
    return hashlib.sha256(repr(img.size).encode() + img.tobytes()).hexdigest()


def _look(pg: _Page, chars, f: _File, found, faint, keep: set[int]) -> _Look:
    """Sort the page's text objects; operators with visible text are added to `keep`."""
    C, out = pg.C, _Look()
    out.size, out.pixels, out.words = pg.size, _digest(pg.img), _words(chars)
    out.text = "".join(c.u for c in chars if not c.why)
    objs: dict = {}
    for c in chars:
        if c.box and c.obj:
            objs.setdefault(_addr(c.obj), []).append(c)
    if faint and any(c.why == "faint" and _says(c.u) for c in chars):
        found = True
    for k, o in enumerate(_objects(pg.page)):
        members = objs.get(_addr(o.raw), [])
        if not members:
            continue
        n = _number(C, o.raw)
        hidden = [c for c in members if c.why and c.why != "mask" and (faint or c.why != "faint")] if found else []
        seen = [c for c in members if c not in hidden and not c.blank]
        out.hid.update((c.u, c.box) for c in hidden)
        if not hidden or seen and not _says("".join(c.u for c in hidden)):
            keep.add(n)
        elif seen:
            keep.add(n)
            out.picture = True
            out.half[k], out.boxes[k] = n, [c.box for c in hidden]
        else:
            out.off.add(k)
            out.boxes[k] = [c.box for c in hidden]
            out.marks.add(n)
            if C.FPDFTextObj_GetTextRenderMode(o.raw) >= 4 or not n:             # it also shapes what is drawn after it
                out.picture = True
            if any(c.why == "no shape" for c in hidden):
                out.ink.add(k)
            if any(c.why == "tiny" for c in hidden):
                out.tiny.add(k)
            continue
        out.chars.update((c.u, c.box) for c in seen if (not c.why or c.why == "faint") and _meaning(c.u))
    if found:
        out.marks |= f.unlisted_marks
    if out.half:
        out.img = zlib.compress(pg.img.tobytes(), 1)
    return out


# ------------------------------------------------------------------------------------------------ content streams

def _holders(pdf, only=None):
    """Every content stream that draws on a page, with a key that holds for this file only: saving can change the numbers."""
    seen: set = set()
    for i, page in enumerate(pdf.pages):
        if only is not None and i not in only:
            continue
        yield ("page", i), page.obj
        annots = page.obj.get("/Annots")
        todo = [ap for x in (annots if isinstance(annots, pikepdf.Array) else [])
                if isinstance(x, pikepdf.Dictionary) and (ap := _appearance(x)) is not None]
        todo += [x for x in _values(page.resources, "/XObject") if isinstance(x, pikepdf.Stream) and x.get("/Subtype") == pikepdf.Name.Form]
        while todo:
            x = todo.pop()
            if x.objgen not in seen:
                seen.add(x.objgen)
                yield x.objgen, x
                todo += _own_forms(x)


def _write(pdf, holder, instructions):
    data = pikepdf.unparse_content_stream(instructions)
    if isinstance(holder, pikepdf.Stream):
        holder.write(data)
    else:
        holder.Contents = pdf.make_stream(data)


def _saved(pdf):
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


def _marked(data):
    """The file with a number at every show operator, and the numbers in each content stream."""
    n, numbers = 0, {}
    with pikepdf.open(io.BytesIO(data)) as pdf:
        for key, holder in _holders(pdf):
            out, first = [], n
            for ins in pikepdf.parse_content_stream(holder):
                if _is_show(ins):
                    n += 1
                    out += [_ins("BDC", [pikepdf.Name(MARK), pikepdf.Dictionary(N=n)]), ins, _ins("EMC")]
                else:
                    out.append(ins)
            numbers[key] = set(range(first + 1, n + 1))
            if n > first:
                _write(pdf, holder, out)
        return _saved(pdf), numbers


def _is_show(ins):
    return str(ins.operator) in ("Tj", "TJ", "'", '"')


def _lead(ins):
    """Sum of the numbers before the first text of a TJ: the object starts after them."""
    total = 0.0
    if str(ins.operator) == "TJ":
        for x in ins.operands[0]:
            if isinstance(x, pikepdf.String):
                if len(bytes(x)):
                    break
            else:
                total += float(x)
    return total


def _advance(first, after, places):
    """The TJ that moves as far as the removed operators from `first` up to `after` did, or nothing if that is unknown."""
    a, b = places.get(first[0]), places.get(after[0])
    if not a or not b:
        return []
    (ux, uy, x0, y0), (vx, vy, x1, y1) = a, b
    k, m = _lead(first[1]) / 1000, _lead(after[1]) / 1000
    dx, dy, size = (x1 + m * vx) - (x0 + k * ux), (y1 + m * vy) - (y0 + k * uy), ux * ux + uy * uy
    return [_ins("TJ", [pikepdf.Array([round(-1000 * (dx * ux + dy * uy) / size, 4)])])] if size else []


def _without(instructions, first, marks, places):
    """The stream without the operators in `marks`. Text that follows on the same line keeps its place."""
    out: list = []
    n, gap, at = first, None, 0                          # gap: first removed operator of a run, `at`: where it stood
    for ins in instructions:
        op = str(ins.operator)
        if op in NEW_LINE:
            gap = None
        if not _is_show(ins):
            out.append(ins)
            continue
        n += 1
        if n in marks:
            out += _show_repl(op, ins.operands)
            if gap is None:
                gap, at = (n, ins), len(out)
            continue
        if gap and not _shown(ins):                      # only moves; the place of the next text has it included
            continue
        if gap:
            out[at:at] = _advance(gap, (n, ins), places)
            gap = None
        out.append(ins)
    return out


def _code_size(font):
    """Bytes per character code, or 0 if that varies."""
    if not isinstance(font, pikepdf.Dictionary):
        return 0
    if font.get("/Subtype") != pikepdf.Name.Type0:
        return 1
    return 2 if re.fullmatch(r"/(Identity|.*-(UCS2|UTF16))-[HV]", str(font.get("/Encoding", ""))) else 0


def _split(data, numbers, marks):
    """The file with one operator per character code for the operators in `marks`: hidden and visible ones come apart."""
    with pikepdf.open(io.BytesIO(data)) as pdf:
        for key, holder in _holders(pdf):
            if not numbers[key] & marks:
                continue
            res = holder.get("/Resources") if isinstance(holder, pikepdf.Stream) else pdf.pages[key[1]].resources
            out, n, size = [], min(numbers[key]) - 1, 0
            for ins in pikepdf.parse_content_stream(holder):
                op, a = str(ins.operator), ins.operands
                n += _is_show(ins)
                if op == "Tf":
                    size = _code_size(_entry(res, "/Font", a[0]))
                if not _is_show(ins) or n not in marks or not size:
                    out.append(ins)
                    continue
                out += _show_repl(op, a)
                for x in a[-1] if op == "TJ" else [a[-1]]:
                    if isinstance(x, pikepdf.String):
                        raw = bytes(x)
                        out += [_ins("Tj", [pikepdf.String(raw[j:j + size])]) for j in range(0, len(raw), size)]
                    else:
                        out.append(_ins("TJ", [pikepdf.Array([x])]))
            _write(pdf, holder, out)
        return _saved(pdf)


def _unshare(data, pages):
    """The file with copies of the forms on these pages, so that text hidden here and seen on another page can go here."""
    with pikepdf.open(io.BytesIO(data)) as pdf:
        for i in pages:
            done: dict = {}

            def own(res):
                res = pikepdf.Dictionary({k: res[k] for k in res.keys()})
                if isinstance(res.get("/XObject"), pikepdf.Dictionary):
                    res.XObject = pikepdf.Dictionary({k: own_form(x) for k, x in res.XObject.items()})
                return res

            def own_form(x):
                if not isinstance(x, pikepdf.Stream) or x.get("/Subtype") != pikepdf.Name.Form:
                    return x
                if x.objgen not in done:
                    new = done[x.objgen] = pdf.make_stream(x.read_bytes())
                    for k in x.keys():
                        if k not in ("/Length", "/Filter", "/DecodeParms", "/Resources"):
                            new[k] = x[k]
                    if isinstance(x.get("/Resources"), pikepdf.Dictionary):
                        new.Resources = own(x.Resources)
                return done[x.objgen]

            pdf.pages[i].obj.Resources = own(pdf.pages[i].resources)
        return _saved(pdf)


# ------------------------------------------------------------------------------------------------ pages

def _expected(pdfium, page, look: _Look, limit, places, end):
    """The picture the copy must show: the page with its hidden text off. Decides if the page has to become a picture."""
    C, pg, objs = pdfium.raw, _Page(pdfium, page), _objects(page)
    m = C.FS_MATRIX()
    for o in objs:
        if o.type == C.FPDF_PAGEOBJ_TEXT and (n := _number(C, o.raw)) and n not in places:
            size = ctypes.c_float()
            C.FPDFTextObj_GetFontSize(o.raw, size)
            C.FPDFPageObj_GetMatrix(o.raw, m)
            places[n] = size.value * m.a, size.value * m.b, m.e, m.f

    def change(ks):
        if time.monotonic() > end:
            raise CleanError(TOO_LONG, code=PDF_SLOW)
        return pg.without([objs[k].raw for k in ks])

    # Where the reader sees something, it is kept as a picture: ink of a glyph that reads as other text, specks of tiny text.
    for group, least in ((look.ink, 1), (look.tiny, FAINT)):
        if group and change(group).getextrema()[1] >= least:
            look.off -= group
            look.picture = look.traces = True
    on = set(look.half)                                  # stays in the picture; the hidden part must not add a pixel
    if change(look.off).getextrema()[1] >= limit:        # an edge beside its cover is seen
        edge = {k for k in look.off if change([k]).getextrema()[1] >= limit}
        look.off -= edge
        on |= edge
        look.picture = look.traces = True
    for k in look.off:
        C.FPDFPageObj_SetIsActive(objs[k].raw, False)
    img = pg.render()
    r, g, b = pg.chops.difference(pg.img, img).split()
    if pg.chops.lighter(pg.chops.lighter(r, g), b).getextrema()[1] >= limit:
        raise CleanError("No copy was made: taking out the hidden text would change what the page shows")
    pg.img = img
    for k in on:
        part = change([k])
        if any(pg.peak(part, x) for x in look.boxes[k]):
            raise CleanError("No copy was made: hidden and visible text are one piece and could not be separated")
    look.pixels = _digest(img)


def _picture(page, w, h):
    """(compressed pixels, their hash, size in pixels, size of the page)"""
    scale = min(PICTURE_SCALE, (MAX_PICTURE_PIXELS / max(w * h, 1.0)) ** 0.5)
    if scale < MIN_PICTURE_SCALE:
        raise CleanError("No copy was made: a page would have to become a picture and is too large for a sharp one")
    img = page.render(scale=scale, may_draw_forms=False).to_pil().convert("RGB")
    raw = img.tobytes()
    return zlib.compress(raw, 6), hashlib.sha256(raw).hexdigest(), img.size, (w, h)


def _to_picture(pdf, i, raw, size, w, h):
    page = pdf.pages[i].obj
    for key in list(page.keys()):
        if key not in ("/Type", "/Parent", "/UserUnit"):
            del page[key]
    im = pdf.make_stream(raw, Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Image, Width=size[0], Height=size[1],
                         ColorSpace=pikepdf.Name.DeviceRGB, BitsPerComponent=8, Filter=pikepdf.Name.FlateDecode)
    page.MediaBox, page.CropBox = pikepdf.Array([0, 0, w, h]), pikepdf.Array([0, 0, w, h])
    page.Rotate = 0                                      # the picture is already turned; also overrides an inherited value
    page.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(Im0=im))
    page.Contents = pdf.make_stream(_picture_content(w, h))


def _picture_content(w, h):
    return f"q {w:.4f} 0 0 {h:.4f} 0 0 cm /Im0 Do Q".encode()


def _check_picture(page, sha, w, h):
    im = page.obj.Resources.XObject.Im0
    same = hashlib.sha256(im.read_bytes()).hexdigest() == sha and page.obj.Contents.read_bytes() == _picture_content(w, h)
    if not same or "/Annots" in page.obj or set(page.obj.Resources.keys()) != {"/XObject"} or len(page.obj.Resources.XObject.keys()) != 1:
        raise CleanError("No copy was made: a page picture is not the page that was checked")


# ------------------------------------------------------------------------------------------------ the rest of the file

BOOKMARK = "a bookmark title"
CJK_PIECES = re.compile(f"(?=([\u2e80-\ud7ff\U00020000-\U0003ffff]{{{PIECE_CJK}}}))")
NO_TEXT = {      # often equal to a short text by chance
    "/Ordering", "/Registry", "/CharSet", "/FontFamily", "/ID", "/Lookup", "/ColorSpace", "/CS", "/CheckSum", "/CreationDate", "/ModDate", "/M", "/DA"}
PLACES = {"/Contents": "a comment", "/RC": "a comment", "/V": "a form field", "/DV": "a form field", "/TU": "a form field", "/T": "a form field",
          "/URI": "a link", "/Alt": "a description for screen readers", "/ActualText": "a description for screen readers"}


def _plain(text):
    """For comparing: without spaces, case and letter variants."""
    return "".join(unicodedata.normalize("NFKC", text).casefold().split()).replace("\u00ad", "")


def _elsewhere(x):
    return isinstance(x, pikepdf.Object) and x.is_indirect


def _bookmarks(pdf):
    seen: set = set()
    todo = [pdf.Root.get("/Outlines")]
    while todo:
        o = todo.pop()
        if isinstance(o, pikepdf.Dictionary) and o.objgen not in seen:
            seen.add(o.objgen)
            todo += [o.get("/First"), o.get("/Next")]
    return seen


# what a hit means: listed; no copy; no copy when it is a full piece, else listed; listed when it is a full piece, else nothing
LIST, BLOCK, BLOCK_LONG, LIST_LONG = range(4)


def _strings(pdf):
    """(text, where, what a hit means) of every string in the file outside the content streams."""
    bookmarks = _bookmarks(pdf)
    for obj in pdf.objects:
        todo = [(obj, "")]
        while todo:
            o, key = todo.pop()
            if isinstance(o, pikepdf.String):
                yield str(o), "a script" if key == "/JS" else BOOKMARK if key == BOOKMARK else PLACES.get(key, "another property"), \
                    BLOCK if key == "/JS" else LIST_LONG if key in NO_TEXT else LIST
            elif isinstance(o, pikepdf.Array):
                todo += [(x, key) for x in o if not _elsewhere(x)]
            elif isinstance(o, (pikepdf.Dictionary, pikepdf.Stream)):
                for k in o.keys():
                    if not _elsewhere(o[k]):
                        todo.append((o[k], key if key in NO_TEXT else BOOKMARK if k == "/Title" and o is obj and obj.objgen in bookmarks else k))


def _streams(pdfium, pdf, end):
    """The same for streams: text in the property lists of drawn content, and everything in streams that no page draws."""
    drawn, skip = set(), set()
    for page in pdf.pages:
        drawn |= _look_into(page)[0].drawn
        parts = page.obj.get("/Contents")
        skip |= {x.objgen for x in (parts if isinstance(parts, pikepdf.Array) else [parts]) if isinstance(x, pikepdf.Stream)}
        yield _properties(page.obj), "a property list in a page", BLOCK
    attached = {f.objgen for o in pdf.objects if isinstance(o, pikepdf.Dictionary) and isinstance(o.get("/EF"), pikepdf.Dictionary)
                for f in (o.EF[k] for k in o.EF.keys()) if isinstance(f, pikepdf.Stream)}
    fonts = {o[k].objgen for o in pdf.objects if isinstance(o, pikepdf.Dictionary) for k in ("/FontFile", "/FontFile2", "/FontFile3", "/ToUnicode", "/CIDSet")
             if isinstance(o.get(k), pikepdf.Stream)}
    drawings = []
    for x in pdf.objects:
        if not isinstance(x, pikepdf.Stream) or x.objgen in skip | fonts or x.get("/Subtype") == pikepdf.Name.Image or \
                x.get("/Type") in (pikepdf.Name.ObjStm, pikepdf.Name.XRef):
            continue
        if time.monotonic() > end:
            raise CleanError(TOO_LONG, code=PDF_SLOW)
        if x.objgen in drawn:
            yield _properties(x), "a property list in a page", BLOCK
            continue
        raw = x.read_bytes()
        where = "an attached file" if x.objgen in attached else "other data in the file"
        if x.get("/Subtype") == pikepdf.Name.Form or x.get("/PatternType") == 1 or "/BBox" in x:
            drawings.append(x)
            where = "a drawing that no page shows"
        rule = BLOCK_LONG if where == "other data in the file" else BLOCK          # a year or a name in a color profile
        for code in ("utf-8", "utf-16-be", "utf-16-le"):
            yield raw.decode(code, "ignore"), where, rule
        if where != "an attached file" and re.search(rb"T[jJ]|['\"]", raw):
            yield _raw_shown(x), where, rule
    if len(drawings) > MAX_STREAMS:
        yield None, "drawings that no page shows (too many)", LIST
    yield from _drawings(pdfium, drawings[:MAX_STREAMS])
    if attached:                                         # may be packed or need another program to read
        yield None, "attached files", LIST


def _raw_shown(stream):
    """The bytes of the show operators, joined; also from data that is not a drawing at all."""
    out = b""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            instructions = pikepdf.parse_content_stream(stream)
    except (pikepdf.PdfError, TypeError, ValueError):
        return ""
    for ins in instructions:
        try:
            out += _shown(ins) or b""
        except UnicodeDecodeError:                       # an operator of random bytes
            pass
    return out.decode("latin-1")


def _properties(stream):
    out: list = []
    for ins in pikepdf.parse_content_stream(stream):
        if not _is_show(ins):
            todo = list(ins.operands)
            while todo:
                o = todo.pop()
                if isinstance(o, pikepdf.String):
                    out.append(str(o))
                elif isinstance(o, pikepdf.Array):
                    todo += list(o)
                elif isinstance(o, pikepdf.Dictionary):
                    todo += [o[k] for k in o.keys()]
    return " ".join(out)


def _drawings(pdfium, streams):
    """What PDFium reads when each of these is drawn on a page of its own."""
    if not streams:
        return
    with pikepdf.new() as scratch:
        for x in streams:
            page = scratch.add_blank_page(page_size=(1000, 1000))
            form = scratch.copy_foreign(x)
            form.Subtype = pikepdf.Name.Form
            if "/Matrix" in form:
                del form.Matrix
            page.obj.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(X=form))
            page.obj.Contents = scratch.make_stream(b"/X Do")
        doc = pdfium.PdfDocument(_saved(scratch))
    try:
        for page in doc:
            yield page.get_textpage().get_text_range(), "a drawing that no page shows", BLOCK
            page.close()
    finally:
        doc.close()


def _pieces(text):
    return {text[j:j + PIECE] for j in range(len(text) - PIECE + 1)} | set(CJK_PIECES.findall(text))


def _still_there(pdfium, data, removed, visible, end):
    """Where removed text still occurs that is nowhere visible, and places that were not searched."""
    texts = {t for x in removed if (t := _plain(x))}
    long = {p for t in texts for p in _pieces(t) if p not in visible}
    short = {t for t in texts if not _pieces(t) and t not in visible}
    also: dict = {}
    missed: list = []
    size = 0
    with pikepdf.open(io.BytesIO(data)) as pdf:
        for text, where, rule in itertools.chain(_strings(pdf), _streams(pdfium, pdf, end)):
            if text is None:
                missed.append(where)
                continue
            size += len(text)
            if size > MAX_SEARCH:
                missed.append("the rest of a very large file")
                break
            text = _plain(text)
            full = long & _pieces(text) if long else set()
            hits = full if rule == LIST_LONG else full | {p for p in short if p in text}
            if full and rule in (BLOCK, BLOCK_LONG) or rule == BLOCK and any(len(p) >= SHORT for p in hits):
                raise CleanError(f"No copy was made: hidden text of a page is also in {where}", code=PDF_ELSEWHERE)
            if hits:
                p = max(hits, key=lambda x: (len(x), -text.index(x)))
                also[p, where] = {"text": p, "where": where}
    return list(also.values()), missed


# ------------------------------------------------------------------------------------------------ the whole file

class _Refused(Exception):
    """Taking the text out alone did not work on these pages."""


def remove_hidden(data: bytes, faint: bool = False) -> tuple[bytes, dict]:
    from .pdf_flatten import _pdfium
    pdfium = _pdfium()
    end = time.monotonic() + MAX_SECONDS
    try:
        with pikepdf.open(io.BytesIO(data)) as pdf:
            if pdf.is_encrypted:
                raise Unsupported("This PDF is protected by an owner password: it can be checked, but no copy can be made", code=PDF_RESTRICTED)
    except pikepdf.PasswordError as e:
        raise CleanError("The PDF needs a password to be opened", code=PDF_PASSWORD) from e
    except pikepdf.PdfError:
        pass                                             # named by the cleaner
    source = clean_pdf(data, METADATA).data
    try:
        with pikepdf.open(io.BytesIO(source)) as pdf:
            _strip_actual(pdf)
            source = _saved(pdf)
        replaced, notes = _replacements(pdfium, data, source, end)
        if _pixels(pdfium, data, end, False) != _pixels(pdfium, source, end, False):
            raise CleanError("No copy was made: a page does not look the same after the metadata was removed")
        as_picture: set[int] = set()
        start = _look_at(source, None, faint, end)
        while True:
            try:
                return _attempt(pdfium, source, copy.deepcopy(start), faint, end, as_picture, replaced, notes)
            except _Refused as e:                        # start again, with these pages as pictures
                if set(e.args[0]) <= as_picture:
                    raise CleanError("No copy was made: a page did not pass the check") from e
                as_picture |= set(e.args[0])
    except pdfium.PdfiumError as e:
        raise CleanError("The PDF could not be drawn for the check") from e
    except _FAILS as e:
        raise CleanError("No copy was made: the content of the file could not be read") from e


def _pixels(pdfium, data, end, flat=True):
    """page -> hash of what it shows, and its text; flat: with form fields, which damaged files may draw differently"""
    out, doc = {}, pdfium.PdfDocument(data)
    try:
        for i in range(min(len(doc), MAX_PAGES)):
            if time.monotonic() > end:
                raise CleanError(TOO_LONG, code=PDF_SLOW)
            page = _flat_page(pdfium.raw, doc, i, _File()) if flat else doc[i]
            pg = _Page(pdfium, page)
            out[i] = _digest(pg.img), _words(pg.chars()) if flat else ""
            page.close()
    finally:
        doc.close()
    return out


def _look_at(data, only, faint, end, images=()):
    """(marked copy, numbers, report, page -> _Look, operators that must stay) for these pages, or for all."""
    looks: dict = {}
    keep: set[int] = set()
    marked, numbers = _marked(data)

    def each(i, pg, chars, f, found):
        looks[i] = _look(pg, chars, f, found, faint, keep)
        if i in images:
            looks[i].img = zlib.compress(pg.img.tobytes(), 1)

    report = _inspect(marked, end, each, only)
    if time.monotonic() > end or only and only - set(looks):
        raise CleanError(TOO_LONG, code=PDF_SLOW)
    with pikepdf.open(io.BytesIO(data)) as pdf:          # other pages may show the same forms
        for key, _holder in _holders(pdf, set(range(len(pdf.pages))) - set(looks)):
            keep |= numbers[key]
    return marked, numbers, report, looks, keep


def _differs(before: _Look, now: _Look, hidden, limit):
    """limit: for a page that will be a picture, how much a pixel may change when its text is split; 0: the page stays text."""
    from PIL import Image, ImageChops
    if not limit:                                        # a letter lost, or hidden before and now taken for visible
        return bool(now.pixels != before.pixels or before.chars - now.chars or hidden & set(now.chars - before.chars))
    if now.pixels == before.pixels:
        return False
    if before.size != now.size or not before.img or not now.img:
        return True
    a, b = (Image.frombytes("RGB", x.size, zlib.decompress(x.img)) for x in (before, now))
    return max(hi for _lo, hi in ImageChops.difference(a, b).getextrema()) >= limit


def _page(x):
    return x if isinstance(x, int) else x["page"]


def _attempt(pdfium, data, start, faint, end, as_picture, replaced, notes):
    marked, numbers, report, looks, keep = start
    first = state = report                               # state: the last answer for each page
    everything = dict(looks)                             # the same for the looks
    hidden = first["found"] + first["layers"] + (first["faint"] if faint else [])      # whole texts, before a split cuts them
    removed = [x["read"] for x in replaced] + [x["text"] for x in hidden]
    visible = _plain(" ".join(look.text for look in looks.values()))
    pictures: dict = {}                                  # page -> (hash, size)
    traces: set[int] = set()
    apart: set[int] = set()                              # pages whose half hidden operators were split
    own: set[int] = set()                                # pages with their own copy of forms that other pages use too
    once = {i: set(look.hid) for i, look in looks.items()}      # what was found hidden
    limit = VISIBLE if faint else FAINT
    for _turn in range(MAX_ROUNDS):
        todo = {i: look for i, look in looks.items() if look.marks or look.half or i in as_picture and i not in pictures}
        if not todo:
            break
        half = {i for i, look in todo.items() if look.half} - apart
        shared = {i for i, look in todo.items() if look.marks & keep and i not in as_picture} - own
        if half or shared:
            apart, own = apart | half, own | shared
            data = _unshare(_split(data, numbers, {n for i in half for n in todo[i].half.values()}), shared)
        else:
            found = report["found"] + (report["faint"] if faint else [])
            removed += [x["text"] for x in found + report["layers"]]
            data = _edit(pdfium, marked, data, numbers, todo, keep, as_picture, limit, pictures, end)
            traces |= {i for i, look in todo.items() if look.traces or i in as_picture and once[i] - look.hid}
        for only in (set(todo), None):                   # the places of letters in a font that is not embedded depend on the pages
            marked, numbers, report, looks, keep = _look_at(data, only, faint, end, as_picture - set(pictures))      # read before
            wrong = {i for i, look in looks.items() if i not in pictures and _differs(everything[i], look, once[i], limit if i in as_picture else 0)}
            if not wrong:
                break
        state = {k: v if k == "pages" else [x for x in v if _page(x) - 1 not in looks] + report[k] for k, v in state.items()}
        for i, look in looks.items():
            once[i] |= look.hid
            everything[i] = look
        if wrong:
            raise _Refused(wrong)
    else:
        raise CleanError("No copy was made: hidden text was still found after several passes")
    if as_picture - set(pictures):
        raise CleanError("No copy was made: a page did not pass the check")
    if state["found"] or state["layers"] or state["different"] or faint and state["faint"]:
        raise _Refused({x["page"] - 1 for key in ("found", "layers", "different", "faint") for x in state[key]})
    # the finished file: every page as it was last looked at
    final = _pixels(pdfium, data, end)
    if any(final[i] != (look.pixels, look.words) for i, look in everything.items()):
        raise CleanError("No copy was made: the finished file does not look like the one that was checked")
    with pikepdf.open(io.BytesIO(data)) as pdf:
        for i, (sha, w, h) in pictures.items():
            _check_picture(pdf.pages[i], sha, w, h)
    report = state
    also, not_searched = _still_there(pdfium, data, removed, visible, end)
    lost = {key: [x for x in first[key] if x["page"] - 1 in pictures] for key in ("not_compared", "faint")}
    notes = _merged(report["not_compared"], lost["not_compared"], notes)
    pale = report["faint"] if faint else _merged(report["faint"], lost["faint"])
    whole = not notes and not not_searched and all(len(x["text"]) < SHORT or x["where"] == BOOKMARK for x in also)
    return data, {"outcome": "checked" if whole else "partly checked", "removed": len(hidden), "replaced": replaced,
                  "pictures": sorted(i + 1 for i in pictures), "traces": sorted(i + 1 for i in traces), "also_in": also, "not_searched": not_searched,
                  "pages": report["pages"], "faint": pale, "redact": report["redact"], "not_compared": notes}


def _merged(*lists):
    out: list = []
    for x in [x for part in lists for x in part]:
        if x not in out:
            out.append(x)
    return sorted(out, key=lambda x: x["page"])


def _replacements(pdfium, data, stripped, end):
    """Pages whose /ActualText says something else than the page, and pages where that cannot be compared."""
    out: list = []
    notes: list = []
    with pikepdf.open(io.BytesIO(data)) as pdf:
        pages = [i for i in range(min(len(pdf.pages), MAX_PAGES)) if _look_into(pdf.pages[i])[0].actual]
    if not pages:
        return out, notes
    a, b = pdfium.PdfDocument(data), pdfium.PdfDocument(stripped)
    try:
        for i in pages:
            if time.monotonic() > end:
                raise CleanError(TOO_LONG, code=PDF_SLOW)
            read, drawn = (_flat_page(pdfium.raw, doc, i, _File()).get_textpage().get_text_range() for doc in (a, b))
            differs = _replaced(read, drawn)
            if differs:
                out.append({"page": i + 1, "read": read, "drawn": drawn})
            elif differs is None:
                notes.append({"page": i + 1, "what": "replacement text"})
    finally:
        a.close()
        b.close()
    return out, notes


def _edit(pdfium, marked, data, numbers, todo, keep, as_picture, limit, pictures, end):
    """The file without the hidden text of the pages in `todo`."""
    take: set[int] = set()
    places: dict = {}
    images: dict = {}
    doc = pdfium.PdfDocument(marked)
    with pikepdf.open(io.BytesIO(data)) as pdf:
        try:
            for i, look in todo.items():
                page = _flat_page(pdfium.raw, doc, i, _File())
                _expected(pdfium, page, look, limit, places, end)
                if look.picture or i in as_picture or look.marks & keep:
                    images[i] = _picture(page, *page.get_size())
                else:
                    take |= look.marks
                page.close()
        finally:
            doc.close()
        for key, holder in _holders(pdf):
            if numbers[key] & take:
                _write(pdf, holder, _without(pikepdf.parse_content_stream(holder), min(numbers[key]) - 1, take, places))
        for i, (raw, sha, size, (w, h)) in images.items():
            _to_picture(pdf, i, raw, size, w, h)
            pictures[i] = sha, w, h
        return _saved(pdf)
