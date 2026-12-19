"""SVG metadata cleaner (XML level, in memory, whitelist of namespaces).

Parsed with the guarded expat parser from zipclean.py: no entity is expanded, no DTD or external entity is
loaded, nothing touches the network. A DOCTYPE without an internal subset is accepted and dropped; a DOCTYPE
with an internal subset (entity declarations) is refused. SVGZ (gzip) is refused.

Kept: elements and attributes in the SVG, xlink and xml namespaces (rendered content, ids, styles).
Dropped: <metadata>; every element, attribute and namespace declaration in any other namespace (Inkscape,
Sodipodi, Adobe, Sketch, Figma, Affinity, RDF, Dublin Core, licence data, ...); comments; processing
instructions; the DOCTYPE; Adobe extension wrappers (foreignObject holding only foreign-namespace data);
generator boilerplate in <desc> ("Created with ..."). <title> and <desc> are kept unless drop_title_desc is
set (visible to screen readers and tooltips, so removing them is a content change).
Refused: <script>, event-handler attributes, <foreignObject> with real content, xml-stylesheet instructions,
external references (href, xlink:href, url(...), @import other than "#fragment" or data:), too large or too
deeply nested documents. Embedded data: payloads (images, nested SVG) are decoded, cleaned with the zipclean
member cleaners and re-encoded; a payload without a cleaner follows unknown_members ("abort" refuses, "omit"
removes it as a content change, "keep" keeps it and reports it in kept_unclean). CSS comments are removed from
<style> and style attributes; all data-* attributes are dropped.

Reusable by other cleaners (EPUB): strip_css_comments, clean_data_uris, check_data_uris.
"""
from __future__ import annotations

import base64
import binascii
import re
from urllib.parse import unquote_to_bytes
from xml.parsers import expat

from . import CleanError, CleanOutcome, Unsupported
from . import zipclean as zc
from .zipclean import XML_URI, XMLNS_URI, Node

FORMAT = "svg"

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
_ELEM_NS = (SVG_NS,)
_ATTR_NS = ("", XLINK_NS, XML_URI)
_DECL_NS = (SVG_NS, XLINK_NS, XML_URI)

_MAX_BYTES = 64 * 1024 * 1024
_MAX_DEPTH = 256
_MAX_NODES = 1_000_000

_CATEGORIES = (
    ("http://www.inkscape.org/", "Inkscape data"),
    ("http://sodipodi.sourceforge.net/", "Inkscape data"),
    ("http://ns.adobe.com/", "Adobe data"),
    ("http://www.bohemiancoding.com/", "Sketch data"),
    ("http://www.figma.com/", "Figma data"),
    ("http://ns.serif.com/", "Affinity data"),
    ("http://www.serif.com/", "Affinity data"),
    ("http://www.w3.org/1999/02/22-rdf-syntax-ns#", "RDF metadata"),
    ("http://purl.org/dc/", "Dublin Core metadata"),
    ("http://creativecommons.org/", "licence metadata"),
    ("http://web.resource.org/cc/", "licence metadata"),
)
_OTHER_NS = "data from other XML extensions"
_GENERATOR_DESC = re.compile(r"\s*Created with\b", re.IGNORECASE)
_SNIFF_RE = re.compile(
    r"\A(?>\s+|<\?xml[^?]*(?:\?(?!>)[^?]*)*\?>|<!--[^-]*(?:-(?!->)[^-]*)*-->|<!DOCTYPE[^>\[]*(?:\[[^\]]*\])?\s*>)*"
    r"<(?:[A-Za-z_][\w.\-]*:)?svg[\s>/]")   # atomic groups: no backtracking on hostile prologs
_CSS_BAD = re.compile(r"@import|(?<![\w-])(?:-[a-z]+-)?image-set\(|(?<![\w-])src\(", re.IGNORECASE)
_CSS_ATTRS = frozenset(("style", "fill", "stroke", "filter", "clip-path", "mask", "marker-start", "marker-mid",
                        "marker-end", "cursor"))
_ANIM = frozenset(("set", "animate", "animateColor", "animateTransform"))
_ANIM_VALUES = ("to", "from", "by", "values")
_WS = " \t\r\n\f"


def sniff(data: bytes) -> bool:
    head = bytes(data[:8192])
    if head[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = head.decode("utf-16", errors="ignore")
    else:
        text = head.removeprefix(b"\xef\xbb\xbf").decode("latin-1")
    return _SNIFF_RE.match(text) is not None


def _note(lst: list[str], item: str) -> None:
    if item not in lst:
        lst.append(item)


def _category(uri: str) -> str:
    for prefix, name in _CATEGORIES:
        if uri.startswith(prefix):
            return name
    return _OTHER_NS


def _check_href(value: str) -> bool:
    v = value.strip()
    if v.startswith("#"):
        return False
    if v.lower().startswith("data:"):
        return True
    raise Unsupported("SVG refers to something outside the file (link or image)")


def _anim_ok(local: str, get) -> None:
    """set/animate of an href attribute may only point inside the file."""
    if local not in _ANIM:
        return
    name = (get("attributeName") or "").rsplit(":", 1)[-1].strip().lower()
    if name != "href":
        return
    for key in _ANIM_VALUES:
        for part in (get(key) or "").split(";"):
            if part.strip() and not part.strip().startswith("#"):
                raise Unsupported("SVG animates a link to something outside the file")


# ---------------------------------------------------------------- CSS helpers

def strip_css_comments(text: str) -> tuple[str, bool]:
    """Remove /* ... */ comments outside strings (each becomes one space). Returns (text, changed).
    Strip comments before clean_data_uris, so that a comment cannot hide or fake a url()."""
    out: list[str] = []
    i, n, quote = 0, len(text), ""
    while i < n:
        c = text[i]
        if quote:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if c == quote:
                quote = ""
        elif c in "\"'":
            quote = c
            out.append(c)
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            out.append(" ")
            i = n if j < 0 else j + 2
            continue
        else:
            out.append(c)
        i += 1
    res = "".join(out)
    return res, res != text


def _string_end(text: str, i: int) -> int:
    q, j, n = text[i], i + 1, len(text)
    while j < n:
        c = text[j]
        if c == "\\":
            j += 2
            continue
        if c == q:
            return j + 1
        j += 1
    return n


def _scan_css(text: str, on_url) -> str:
    """Call on_url(argument) for every url(...) argument outside CSS strings and return the text with the
    returned values put in place of the arguments. Refuses CSS escapes outside strings, @import, image-set()
    and src(). The whole argument is passed, quotes and spaces inside it included."""
    out: list[str] = []
    last, i, n = 0, 0, len(text)
    while i < n:
        c = text[i]
        if c in "\"'":
            i = _string_end(text, i)
            continue
        if c == "\\":
            raise Unsupported("SVG has a CSS escape (it can hide a reference)")
        if c in "uU" and text[i:i + 4].lower() == "url(" and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] in "_-")):
            k = i + 4
            while k < n and text[k] in _WS:
                k += 1
            if k < n and text[k] in "\"'":
                e = _string_end(text, k)
                if e - 1 <= k or text[e - 1] != text[k]:
                    raise Unsupported("SVG has a malformed url()")
                a0, a1, close = k + 1, e - 1, e
                while close < n and text[close] in _WS:
                    close += 1
                if close >= n or text[close] != ")":
                    raise Unsupported("SVG has a malformed url()")
            else:
                close = text.find(")", k)
                if close < 0:
                    raise Unsupported("SVG has a malformed url()")
                a0, a1 = k, close
            arg = text[a0:a1]
            if "\\" in arg:
                raise Unsupported("SVG has a CSS escape in a url()")
            out.append(text[last:a0])
            out.append(on_url(arg))
            last = a1
            i = close + 1
            continue
        if c in "@-iIsS" and _CSS_BAD.match(text, i):
            raise Unsupported("SVG CSS imports or refers to something outside the file")
        i += 1
    out.append(text[last:])
    return "".join(out)


# ---------------------------------------------------------------- embedded data: URIs

_MAX_NESTED = 3   # data:image/svg+xml inside data:image/svg+xml ...
_EMBED = "embedded file"
_B64 = "base64"


def _decode_data(uri: str) -> tuple[str, bytes]:
    head, sep, payload = uri.partition(",")
    if not sep:
        raise CleanError("SVG has a malformed data: URI")
    if head.rsplit(";", 1)[-1].strip().lower() == _B64:
        try:
            return head, base64.b64decode(re.sub(r"\s+", "", payload), validate=True)
        except (binascii.Error, ValueError) as exc:
            raise CleanError("SVG has a malformed base64 data: URI") from exc
    return head, unquote_to_bytes(payload)


def _head_key(head: str) -> str:
    """The media type only: parameters such as name= or charset= are not carried over."""
    return head[5:].split(";", 1)[0].strip().lower()


def _encode_data(head: str, raw: bytes) -> str:
    return "data:%s;base64,%s" % (head[5:].split(";", 1)[0].strip(), base64.b64encode(raw).decode("ascii"))


class _Ctx:
    def __init__(self, policy: str, budget: zc.Budget, drop_title_desc: bool, out: CleanOutcome) -> None:
        self.policy, self.budget, self.dt, self.out = policy, budget, drop_title_desc, out


def _embed(uri: str, ctx: _Ctx, depth: int) -> str | None:
    """Clean one data: URI; None means the payload is omitted."""
    out = ctx.out
    head, raw = _decode_data(uri)
    ctx.budget.bytes += len(raw)
    if ctx.budget.bytes > zc.MAX_TOTAL:
        raise CleanError(zc.TOO_BIG)
    if sniff(raw):
        if depth + 1 >= _MAX_NESTED:
            raise Unsupported("SVG embeds SVG images nested too deeply")
        sub = _clean(raw, ctx.dt, ctx.policy, depth + 1, ctx.budget)
        for r in sub.removed:
            _note(out.removed, "embedded file: " + r)
        for lst, dst in ((sub.content_changed, out.content_changed), (sub.warnings, out.warnings),
                         (sub.kept_unclean, out.kept_unclean)):
            for item in lst:
                _note(dst, "%s: %s" % (_EMBED, item))
        return _encode_data(head, sub.data)
    tmp = CleanOutcome(data=b"")
    try:
        cleaned = zc.clean_member(_EMBED, raw, ctx.policy, ctx.budget, 0, tmp)
    except Unsupported as exc:
        if exc.code == zc.ARCHIVE_MEMBER:
            raise Unsupported("SVG embeds data that cannot be cleaned (%s)" % (_head_key(head) or "unknown type"),
                              code=zc.ARCHIVE_MEMBER) from exc
        raise
    for lst, dst in ((tmp.removed, out.removed), (tmp.content_changed, out.content_changed),
                     (tmp.warnings, out.warnings), (tmp.kept_unclean, out.kept_unclean)):
        for item in lst:
            _note(dst, item)
    return None if cleaned is None else _encode_data(head, cleaned)


def _css_arg(arg: str, embed) -> str:
    a = arg.strip()
    if not a or a.startswith("#"):
        return arg
    if a.lower().startswith("data:"):
        return embed(a) or "#"
    raise Unsupported("SVG refers to something outside the file (url() in CSS)")


def clean_data_uris(value, *, budget: zc.Budget, unknown_members: str = "abort", depth: int = 0,
                    whole: bool = False):
    """Clean the data: images in a CSS text, or in one attribute value (whole=True: the value is one data: URI).

    value: str or bytes (bytes are handled as latin-1, so non-ASCII bytes pass through unchanged).
    Every payload is decoded, cleaned (raster/audio/archive cleaners from zipclean, nested SVG with this module)
    and written back as base64 with the media type only. A payload without a cleaner follows unknown_members
    ("abort" raises Unsupported, "omit", "keep"). budget is shared by every call for one document; depth is the
    SVG nesting level (0 from outside). Only url() arguments are looked at, never other CSS text; any url() that is
    not "#..." or data: raises Unsupported, as do CSS escapes, @import, image-set() and src().
    Returns (cleaned, notes): cleaned has the type of value (None when whole=True and the payload was omitted);
    notes is a CleanOutcome with empty data holding removed / content_changed / warnings / kept_unclean."""
    policy = zc.check_policy(unknown_members)
    as_bytes = isinstance(value, (bytes, bytearray))
    text = bytes(value).decode("latin-1") if as_bytes else value
    notes = CleanOutcome(data=b"")
    ctx = _Ctx(policy, budget, False, notes)

    def embed(uri: str) -> str | None:
        return _embed(uri, ctx, depth)

    if whole:
        if not text.strip().lower().startswith("data:"):
            raise Unsupported("SVG refers to something outside the file (link or image)")
        res: str | None = embed(text.strip())
    else:
        res = _scan_css(text, lambda arg: _css_arg(arg, embed))
    if res is None:
        return None, notes
    return (res.encode("latin-1") if as_bytes else res), notes


def _swap_text(text: str, *, whole: bool, omit: bool, payloads: list) -> str | None:
    """Replace each data: URI by a placeholder and collect (head, bytes); None when an omitted whole value."""
    def one(uri: str) -> str | None:
        head, raw = _decode_data(uri)
        if omit and raw and not sniff(raw) and zc.sniff_blob(raw) is None:
            return None
        payloads.append((head, raw))
        return "\x00data"
    if whole:
        return one(text.strip())
    return _scan_css(text, lambda arg: _css_arg(arg, lambda uri: one(uri)))


def _check_payloads(pa: list, pb: list, drop_title_desc: bool, policy: str, depth: int,
                    ob: zc.Budget, cb: zc.Budget) -> None:
    if len(pa) != len(pb):
        raise CleanError("Cleaned SVG has a different number of embedded images")
    for (ha, ra), (hb, rb) in zip(pa, pb):
        ob.bytes += len(ra)
        cb.bytes += len(rb)
        if ob.bytes > zc.MAX_TOTAL or cb.bytes > zc.MAX_TOTAL:
            raise CleanError(zc.TOO_BIG)
        if _head_key(ha) != _head_key(hb):
            raise CleanError("Cleaned SVG changed the type of an embedded image")
        if sniff(ra):
            if not sniff(rb) or depth + 1 >= _MAX_NESTED:
                raise CleanError("Cleaned SVG changed an embedded SVG image")
            _check(ra, rb, drop_title_desc, policy, depth + 1, ob, cb)
        elif zc.sniff_blob(ra) is None:
            if ra != rb or (ra and policy != "keep"):
                raise CleanError("Cleaned SVG changed an embedded image that has no cleaner")
        else:
            zc.check_blob(_EMBED, ra, rb, policy, ob, cb, 0)


def check_data_uris(original, cleaned, *, unknown_members: str = "abort", depth: int = 0,
                    whole: bool = False, budgets: tuple | None = None) -> None:
    """Check clean_data_uris: the text outside the payloads is identical and every payload pair is equivalent.
    Raises CleanError. budgets: optional (original, cleaned) zc.Budget pair shared for one document."""
    policy = zc.check_policy(unknown_members)
    ta = bytes(original).decode("latin-1") if isinstance(original, (bytes, bytearray)) else original
    if cleaned is None:
        if not whole or _swap_text(ta, whole=True, omit=policy == "omit", payloads=[]) is not None:
            raise CleanError("Embedded image was removed although it can be cleaned")
        return
    tb = bytes(cleaned).decode("latin-1") if isinstance(cleaned, (bytes, bytearray)) else cleaned
    pa: list = []
    pb: list = []
    ra = _swap_text(ta, whole=whole, omit=policy == "omit", payloads=pa)
    rb = _swap_text(tb, whole=whole, omit=False, payloads=pb)
    if ra != rb:
        raise CleanError("Cleaned text differs from the original outside its embedded images")
    ob, cb = budgets if budgets else (zc.Budget(), zc.Budget())
    _check_payloads(pa, pb, False, policy, depth, ob, cb)


# ---------------------------------------------------------------- parsing

def _parse(data: bytes) -> tuple[Node, dict]:
    """Return (root, flags). flags: doctype / comments / pis (bool)."""
    if len(data) > _MAX_BYTES:
        raise CleanError(zc.TOO_BIG)
    flags = {"doctype": False, "comments": False, "pis": False}
    p = zc.make_parser()
    p.ordered_attributes = True
    p.buffer_text = True

    def doctype(_name, _system, _public, has_internal_subset):
        if has_internal_subset:
            raise Unsupported("SVG with a DOCTYPE internal subset (entity declarations) is refused")
        flags["doctype"] = True

    def comment(_t):
        flags["comments"] = True

    def pi(target, _d):
        if target.lower() == "xml-stylesheet":
            raise Unsupported("SVG references a stylesheet (xml-stylesheet)")
        flags["pis"] = True

    stack: list[Node] = []
    scopes: list[dict[str, str]] = [{"xml": XML_URI}]
    root: list[Node] = []
    count = [0]

    def resolve(qname: str, scope: dict[str, str], is_elem: bool) -> tuple[str, str]:
        if ":" in qname:
            prefix, local = qname.split(":", 1)
            if prefix not in scope:
                raise CleanError("SVG uses an undeclared namespace prefix: %r" % prefix)
            return scope[prefix], local
        return (scope.get("", "") if is_elem else ""), qname

    def start(qname, attrs):
        if len(stack) >= _MAX_DEPTH:
            raise CleanError("SVG is nested too deeply")
        count[0] += 1
        if count[0] > _MAX_NODES:
            raise CleanError("SVG has too many elements")
        pairs = [(attrs[i], attrs[i + 1]) for i in range(0, len(attrs), 2)]
        scope = scopes[-1]
        decl = None
        for k, v in pairs:
            if k == "xmlns" or k.startswith("xmlns:"):
                if decl is None:
                    decl = dict(scope)
                decl["" if k == "xmlns" else k[6:]] = v
        if decl is not None:
            scope = decl
        scopes.append(scope)
        uri, local = resolve(qname, scope, True)
        out = []
        for k, v in pairs:
            if k == "xmlns" or k.startswith("xmlns:"):
                out.append((k, XMLNS_URI, k[6:] or "xmlns", v))
            else:
                u, loc = resolve(k, scope, False)
                out.append((k, u, loc, v))
        node = Node(qname, uri, local, out)
        if stack:
            stack[-1].children.append(node)
        else:
            root.append(node)
        stack.append(node)

    def end(_name):
        stack.pop()
        scopes.pop()

    def chars(text):
        if stack:
            ch = stack[-1].children
            if ch and isinstance(ch[-1], str):
                ch[-1] += text
            else:
                ch.append(text)

    p.StartDoctypeDeclHandler = doctype
    p.CommentHandler = comment
    p.ProcessingInstructionHandler = pi
    p.StartElementHandler, p.EndElementHandler, p.CharacterDataHandler = start, end, chars
    try:
        p.Parse(data, True)
    except expat.ExpatError as exc:
        raise CleanError("SVG is not well-formed XML: %s" % exc) from exc
    if not root:
        raise CleanError("SVG has no root element")
    if (root[0].uri, root[0].local) != (SVG_NS, "svg"):
        raise Unsupported("Not an SVG document (root element is not svg)")
    return root[0], flags


# ---------------------------------------------------------------- cleaning

def _text_of(node: Node) -> str:
    return "".join(c for c in node.children if isinstance(c, str))


def _adobe_wrapper(node: Node) -> bool:
    """foreignObject that only wraps Adobe/foreign-namespace editor data (the Illustrator switch/foreignObject)."""
    ext = next((v for _q, _u, loc, v in node.attrs if loc == "requiredExtensions"), "")
    if "ns.adobe.com" not in ext:
        return False
    return all(isinstance(c, str) and not c.strip() or (not isinstance(c, str) and c.uri not in _ELEM_NS)
               for c in node.children)


def clean_svg(data: bytes, *, drop_title_desc: bool = False, unknown_members: str = "abort") -> CleanOutcome:
    """unknown_members: what to do with an embedded data: payload that has no cleaner (same values as clean_zip:
    "abort" refuses, "omit" removes it and reports a content change, "keep" keeps it and reports it as not cleaned)."""
    return _clean(bytes(data), drop_title_desc, zc.check_policy(unknown_members), 0, zc.Budget())


def _clean(data: bytes, drop_title_desc: bool, policy: str, depth: int, budget: zc.Budget) -> CleanOutcome:
    if data[:2] == b"\x1f\x8b":
        raise Unsupported("SVGZ (compressed SVG) is not supported. Unpack it first.")
    root, flags = _parse(data)
    out = CleanOutcome(data=b"")

    ctx = _Ctx(policy, budget, drop_title_desc, out)

    def embed(uri: str) -> str | None:
        return _embed(uri, ctx, depth)

    def rewrite_css(text: str) -> str:
        text, changed = strip_css_comments(text)
        if changed:
            _note(out.removed, "CSS comments")
        return _scan_css(text, lambda arg: _css_arg(arg, embed))

    def drop_attr_note(u: str) -> None:
        _note(out.removed, _category(u))

    def clean_attrs(node: Node) -> None:
        _anim_ok(node.local, lambda k: next((v for _q, u, loc, v in node.attrs if u == "" and loc == k), None))
        kept = []
        for a in node.attrs:
            q, u, loc, v = a
            if u == XMLNS_URI:
                if v in _DECL_NS:
                    kept.append(a)
                else:
                    drop_attr_note(v)
                continue
            if u not in _ATTR_NS:
                drop_attr_note(u)
                continue
            if u == "" and loc.startswith("data-"):
                _note(out.removed, "custom data-* attributes")
                continue
            if u == "" and loc.lower().startswith("on"):
                raise Unsupported("SVG has a script event handler (%s)" % loc)
            if loc == "href" and u in ("", XLINK_NS):
                if _check_href(v):
                    new_uri = embed(v.strip())
                    if new_uri is None:
                        continue
                    a = (q, u, loc, new_uri)
            elif (u == "" and (loc in _CSS_ATTRS or (node.local in _ANIM and loc in _ANIM_VALUES))) \
                    or "url(" in v.lower():
                a = (q, u, loc, rewrite_css(v))
            kept.append(a)
        node.attrs = kept

    def walk(node: Node) -> None:
        clean_attrs(node)
        new: list = []
        for c in node.children:
            if isinstance(c, str):
                new.append(c)
                continue
            if c.uri not in _ELEM_NS:
                _note(out.removed, _category(c.uri) if c.uri else _OTHER_NS)
                continue
            loc = c.local
            if loc == "script":
                raise Unsupported("SVG contains a script")
            if loc == "metadata":
                _note(out.removed, "metadata element")
                continue
            if loc == "foreignObject":
                if _adobe_wrapper(c):
                    _note(out.removed, "Adobe data")
                    continue
                raise Unsupported("SVG contains a foreignObject (embedded foreign content)")
            if loc in ("title", "desc"):
                if drop_title_desc:
                    _note(out.removed, "title and description text")
                    _note(out.content_changed, "title and description text")
                    continue
                if loc == "desc" and _GENERATOR_DESC.match(_text_of(c)) and all(isinstance(x, str) for x in c.children):
                    _note(out.removed, "generator note")
                    continue
                _note(out.kept, "title and description text")
            if loc == "style":
                if all(isinstance(x, str) for x in c.children):
                    c.children = [rewrite_css(_text_of(c))] if c.children else []
                else:
                    raise Unsupported("SVG has a style element with child elements")
            walk(c)
            new.append(c)
        merged: list = []
        for c in new:
            if isinstance(c, str) and merged and isinstance(merged[-1], str):
                merged[-1] += c
            else:
                merged.append(c)
        node.children = merged

    walk(root)
    if flags["doctype"]:
        _note(out.removed, "DOCTYPE declaration")
    if flags["comments"]:
        _note(out.removed, "XML comments")
    if flags["pis"]:
        _note(out.removed, "processing instructions")
    out.data = zc.serialize(root)
    return out


# ---------------------------------------------------------------- independent checker

def _split(name: str) -> tuple[str, str]:
    u, _, loc = name.rpartition("}")
    return u, loc


def _events(data: bytes, *, cleaned: bool, drop_title_desc: bool, policy: str, payloads: list) -> list:
    """Flat event list of the rendered content. Original (cleaned=False): drops what the cleaner may drop.
    Cleaned: nothing is dropped; anything the cleaner must have removed raises instead."""
    if len(data) > _MAX_BYTES:
        raise CleanError(zc.TOO_BIG)
    p = zc.make_parser("}")
    ev: list = []
    st = {"depth": 0, "skip": 0, "desc": None, "style": False}

    def css(value: str) -> str:
        stripped, changed = strip_css_comments(value)
        if changed and cleaned:
            bad("CSS comments")
        return _swap_text(stripped, whole=False, omit=not cleaned and policy == "omit", payloads=payloads) or ""

    def bad(what: str):
        raise CleanError("Cleaned SVG still has %s" % what)

    def start(name, attrs):
        if st["depth"] >= _MAX_DEPTH:
            raise CleanError("SVG is nested too deeply")
        st["depth"] += 1
        if st["skip"]:
            st["skip"] += 1
            return
        uri, loc = _split(name)
        skip = False
        if uri not in _ELEM_NS:
            skip = True
        elif loc == "metadata":
            skip = True
        elif loc in ("title", "desc") and drop_title_desc:
            skip = True
        elif loc == "foreignObject" and "ns.adobe.com" in attrs.get("requiredExtensions", ""):
            skip = True
        if skip:
            if cleaned:
                bad("an element that should be removed (%s)" % (name,))
            st["skip"] = 1
            return
        if st["depth"] == 1 and (uri, loc) != (SVG_NS, "svg"):
            raise CleanError("Cleaned SVG has no svg root")
        if loc in ("script", "foreignObject"):
            raise CleanError("SVG contains a script or foreignObject")
        if loc == "desc":
            st["desc"] = len(ev)
        _anim_ok(loc, attrs.get)
        kept = []
        for a, v in attrs.items():
            au, al = _split(a)
            if au not in _ATTR_NS:
                if cleaned:
                    bad("an attribute in a removed namespace (%s)" % a)
                continue
            if au == "" and al.startswith("data-"):
                if cleaned:
                    bad("a data-* attribute (%s)" % a)
                continue
            if au == "" and al.lower().startswith("on"):
                raise CleanError("SVG has a script event handler")
            if al == "href" and au in ("", XLINK_NS) and v.strip().lower().startswith("data:"):
                nv = _swap_text(v, whole=True, omit=not cleaned and policy == "omit", payloads=payloads)
                if nv is None:
                    continue
                v = nv
            elif (au == "" and (al in _CSS_ATTRS or (loc in _ANIM and al in _ANIM_VALUES))) or "url(" in v.lower():
                v = css(v)
            kept.append((au, al, v))
        if loc == "style":
            st["style"] = True
        ev.append(("s", uri, loc, tuple(sorted(kept))))

    def end(name):
        st["depth"] -= 1
        if st["skip"]:
            st["skip"] -= 1
            return
        if name == SVG_NS + "}style":
            st["style"] = False
        if name == SVG_NS + "}desc" and st["desc"] is not None:
            i = st["desc"]
            st["desc"] = None
            inner = ev[i + 1:]
            if all(e[0] == "t" for e in inner) and _GENERATOR_DESC.match("".join(e[1] for e in inner)):
                if cleaned:
                    bad("a generator note")
                del ev[i:]
                return
        ev.append(("e",))

    def chars(text):
        if not st["skip"]:
            ev.append(("c" if st["style"] else "t", text))

    def ns_decl(_prefix, uri):
        if cleaned and uri is not None and uri not in _DECL_NS:
            bad("a namespace declaration that should be removed (%s)" % uri)

    def refuse(*_a):
        if cleaned:
            bad("a comment, processing instruction or DOCTYPE")

    def pi(target, _d):
        if target.lower() == "xml-stylesheet":
            raise Unsupported("SVG references a stylesheet (xml-stylesheet)")
        refuse()

    def doctype(_n, _s, _p, internal):
        if internal:
            raise Unsupported("SVG with a DOCTYPE internal subset (entity declarations) is refused")
        refuse()

    p.StartElementHandler, p.EndElementHandler, p.CharacterDataHandler = start, end, chars
    p.StartNamespaceDeclHandler = ns_decl
    p.CommentHandler = refuse
    p.ProcessingInstructionHandler = pi
    p.StartDoctypeDeclHandler = doctype
    try:
        p.Parse(data, True)
    except expat.ExpatError as exc:
        raise CleanError("SVG is not well-formed XML: %s" % exc) from exc
    out: list = []
    for e in ev:
        if e[0] in ("t", "c"):
            if out and out[-1][0] == e[0]:
                out[-1] = (e[0], out[-1][1] + e[1])
            else:
                out.append(e)
        else:
            out.append(e)
    out = [("t", css(e[1])) if e[0] == "c" else e for e in out]
    return [e for e in out if not (e[0] == "t" and not e[1].strip())]


def check_equivalent_svg(original: bytes, cleaned: bytes, *, drop_title_desc: bool = False,
                         unknown_members: str = "abort") -> None:
    _check(bytes(original), bytes(cleaned), drop_title_desc, zc.check_policy(unknown_members), 0,
           zc.Budget(), zc.Budget())


def _check(original: bytes, cleaned: bytes, drop_title_desc: bool, policy: str, depth: int,
           ob: zc.Budget, cb: zc.Budget) -> None:
    pa: list = []
    pb: list = []
    a = _events(original, cleaned=False, drop_title_desc=drop_title_desc, policy=policy, payloads=pa)
    b = _events(cleaned, cleaned=True, drop_title_desc=drop_title_desc, policy=policy, payloads=pb)
    if a != b:
        raise CleanError("Cleaned SVG differs from the original in rendered content")
    _check_payloads(pa, pb, drop_title_desc, policy, depth, ob, cb)
