# SPDX-License-Identifier: LGPL-3.0-or-later
#
# Ported from mat2 0.15.0 libmat2/epub.py (https://github.com/jvoisin/mat2), LGPL-3.0-or-later.
# Upstream files carry no per-file licence header; this header is added by the Shiva project.
# Changes from upstream: the book is processed as bytes in memory on top of zipclean.py (resource limits, name
# checks, deterministic zip output, embedded images and audio cleaned with the sibling modules); package metadata
# is filtered with an explicit whitelist instead of being emptied (title and language stay, so the book still
# shows; the unique identifier is replaced by one random UUID written to the package and the table of contents,
# as upstream does); the modification date is reset instead of dropped; the table of contents keeps its
# structural meta tags; members that the manifest does not list follow the unknown-member policy; XML is parsed with a DTD/entity-refusing expat parser; comments and generator tags are removed from
# every page, not only from OPS/*.xml; signed and DRM books are refused (upstream refuses only encryption.xml);
# an independent checker was added.
"""EPUB metadata cleaner.

Public: sniff, clean_epub, check_equivalent_epub. Unknown members follow the zipclean policies
("abort" | "omit" | "keep"). Fonts are kept unchanged and reported in CleanOutcome.kept."""
from __future__ import annotations

import io
import posixpath
import re
import uuid
import zipfile
from urllib.parse import unquote

from . import CleanError, CleanOutcome, Unsupported
from . import svg
from . import zipclean as zc
from .zipclean import Node, note

MIMETYPE = b"application/epub+zip"
OPF_NS = "http://www.idpf.org/2007/opf"
DC_NS = "http://purl.org/dc/elements/1.1/"
NCX_NS = "http://www.daisy.org/z3986/2005/ncx/"
CONT_NS = "urn:oasis:names:tc:opendocument:xmlns:container"
XHTML_NS = "http://www.w3.org/1999/xhtml"
SVG_NS = "http://www.w3.org/2000/svg"
_EDITOR_NS = frozenset([
    "http://www.inkscape.org/namespaces/inkscape",
    "http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd",
])
FIXED_MODIFIED = "1980-01-01T00:00:00Z"

# Removal notes (CleanOutcome.removed) and kept notes (CleanOutcome.kept).
C_PEOPLE = "authors, contributors and publisher"
C_DATES = "publication dates"
C_DESC = "rights, description, subjects and other descriptive metadata"
C_TAGS = "application and descriptive tags (calibre and others)"
C_IDS = "extra identifiers (ISBN and others)"
C_MODIFIED = "last-modified date (reset)"
C_COMMENTS = "comments and processing instructions in book files"
C_PAGES = "generator and descriptive tags in book pages"
C_NCX = "author and generator in the table of contents"
C_LINKS = "links to container metadata"
C_OS = "operating-system leftovers"
C_BOOKMARKS = "reading positions and bookmarks"
C_APPLE = "iTunes metadata"
C_CONTMETA = "container metadata"
K_TITLE = "title (required by EPUB)"
C_ID = "book identifier (replaced with a random one)"
K_FONTS = "embedded fonts (copied unchanged)"

# Package metadata that stays (everything else in <metadata> goes).
_META_NAMES = frozenset(["cover", "fixed-layout", "original-resolution", "primary-writing-mode"])
_META_PROPS = frozenset([
    "rendition:layout", "rendition:orientation", "rendition:spread", "rendition:flow", "rendition:viewport",
    "media:duration", "media:active-class", "media:playback-active-class",
    "schema:accessMode", "schema:accessModeSufficient", "schema:accessibilityFeature",
    "schema:accessibilityHazard", "schema:accessibilitySummary",
    "title-type", "display-seq",
])
_NCX_META = frozenset(["dtb:uid", "dtb:depth", "dtb:totalpagecount", "dtb:maxpagenumber"])
_DC_ATTRS = frozenset([("", "id"), ("", "dir"), (zc.XML_URI, "lang")])
_META_ATTRS = frozenset([("", "name"), ("", "content"), ("", "property"), ("", "refines"), ("", "scheme"),
                         ("", "id"), ("", "dir"), (zc.XML_URI, "lang")])

# Packages whose cleaning would break a signature or a licence: refused (compared in lower case).
_REFUSED = ("meta-inf/encryption.xml", "meta-inf/rights.xml", "meta-inf/signatures.xml", "meta-inf/sinf.xml")
# encryption.xml that only scrambles fonts with the book identifier (not DRM)
_OBFUSCATION = frozenset(["http://www.idpf.org/2008/embedding", "http://ns.adobe.com/pdf/enc#RC"])
_DISPLAY_OPTIONS = "META-INF/com.apple.ibooks.display-options.xml"
_UUID_RE = re.compile(r"urn:uuid:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")
_XHTML_EXT = (".xhtml", ".html", ".htm", ".xht")
_FONT_MAGIC = (b"\x00\x01\x00\x00", b"OTTO", b"true", b"wOFF", b"wOF2", b"ttcf")

_Q = rb"(?:\"[^\"<>\[\]\x00-\x1f\x80-\xff]*\"|'[^'<>\[\]\x00-\x1f\x80-\xff]*')"
_DOCTYPE_RE = re.compile(
    rb"\A(?P<pre>(?:\xef\xbb\xbf)?\s*(?:<\?xml[^>]*\?>)?\s*)"
    rb"(?P<dt><!DOCTYPE\s+(?:html|ncx)(?:\s+PUBLIC\s+" + _Q + rb"(?:\s+" + _Q + rb")?|\s+SYSTEM\s+" + _Q + rb")?\s*>)",
    re.IGNORECASE)


# ---------------------------------------------------------------- sniffing

def sniff(data: bytes) -> bool:
    """True if the zip's 'mimetype' member says application/epub+zip (the member may be anywhere in the
    archive; the output always puts it first). Never raises."""
    if data[:4] != b"PK\x03\x04":
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            info = zf.getinfo("mimetype")
            if info.flag_bits & 1 or info.file_size > 64:
                return False
            with zf.open(info) as fh:
                return fh.read(64).strip() == MIMETYPE
    except Exception:
        return False


# ---------------------------------------------------------------- small helpers

def _drop_reason(name: str) -> str | None:
    """Members that hold only metadata or operating-system leftovers: always removed."""
    base = posixpath.basename(name)
    if name.startswith("__MACOSX/") or base in (".DS_Store", "Thumbs.db", "desktop.ini"):
        return C_OS
    if name == "iTunesMetadata.plist":
        return C_APPLE
    if name == "META-INF/calibre_bookmarks.txt":
        return C_BOOKMARKS
    if name == "META-INF/metadata.xml":
        return C_CONTMETA
    return None


def _target(base_dir: str, href: str) -> str | None:
    h = unquote(href.split("#", 1)[0])
    if not h or "://" in h or h.startswith(("data:", "mailto:")):
        return None
    return posixpath.normpath(posixpath.join(base_dir, h))


def _nodes(node: Node) -> list[Node]:
    return [c for c in node.children if isinstance(c, Node)]


def _child(node: Node, uri: str, local: str) -> list[Node]:
    return [c for c in _nodes(node) if (c.uri, c.local) == (uri, local)]


def _text(node: Node) -> str:
    return "".join(c for c in node.children if isinstance(c, str))


def _only(attrs: list, allowed) -> list:
    return [a for a in attrs if a[1] == zc.XMLNS_URI or (a[1], a[2]) in allowed]


def _split_doctype(data: bytes) -> tuple[bytes, bytes | None]:
    """A plain XHTML doctype (no internal subset) is set aside and written back unchanged; any other
    doctype stays in the data and is refused by the XML parser."""
    m = _DOCTYPE_RE.match(data)
    if not m:
        return data, None
    return data[:m.start("dt")] + data[m.end("dt"):], m.group("dt")


def _with_doctype(xml: bytes, doctype: bytes | None) -> bytes:
    if doctype is None:
        return xml
    i = xml.index(b"\n") + 1
    return xml[:i] + doctype + b"\n" + xml[i:]


def _count_markup(data: bytes) -> int:
    """Comments and processing instructions in an XML part (the parse-and-write below drops them)."""
    body, _dt = _split_doctype(data)
    p = zc.make_parser()
    hits = [0]

    def hit(*_a) -> None:
        hits[0] += 1

    p.CommentHandler = hit
    p.ProcessingInstructionHandler = hit
    zc._parse(p, body)
    return hits[0]


def _prune_xmlns(root: Node) -> None:
    """Drop prefix declarations on the root that no remaining element or attribute uses (they name the
    producing application, for example xmlns:calibre)."""
    used: set[str] = set()
    todo = [root]
    while todo:
        n = todo.pop()
        if ":" in n.qname:
            used.add(n.qname.split(":", 1)[0])
        for q, uri, _l, _v in n.attrs:
            if uri != zc.XMLNS_URI and ":" in q:
                used.add(q.split(":", 1)[0])
        todo.extend(_nodes(n))
    root.attrs = [a for a in root.attrs
                  if not (a[1] == zc.XMLNS_URI and a[0].startswith("xmlns:") and a[0][6:] not in used)]


def _emit(root: Node, doctype: bytes | None = None) -> bytes:
    zc.sort_attrs(root)
    return _with_doctype(zc.serialize(root), doctype)


# ---------------------------------------------------------------- CSS and embedded data: images

_DATA_RE = re.compile(r"(?<![A-Za-z0-9+.\-])data:", re.IGNORECASE)
_CSS_WS = " \t\r\n\f"


def _css_ok(data: bytes) -> bool:
    return b"\x00" not in data and data[:2] not in (b"\xff\xfe", b"\xfe\xff")


def _str_end(text: str, i: int) -> int:
    q, j, n = text[i], i + 1, len(text)
    while j < n:
        if text[j] == "\\":
            j += 2
            continue
        if text[j] == q:
            return j + 1
        j += 1
    return n


def _css_scan(text: str, on_arg) -> str:
    """Call on_arg(argument) for every url(...) argument outside CSS strings; a returned string replaces the
    argument, None leaves it. Ordinary relative references stay as they are. A data: reference anywhere else
    (a string, @import, image-set) cannot be inspected and is refused."""
    out: list[str] = []
    rest: list[str] = []
    last, i, n = 0, 0, len(text)
    while i < n:
        c = text[i]
        if c in "\"'":
            i = _str_end(text, i)
            continue
        if c in "uU" and text[i:i + 4].lower() == "url(" and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] in "_-")):
            k = i + 4
            while k < n and text[k] in _CSS_WS:
                k += 1
            if k < n and text[k] in "\"'":
                e = _str_end(text, k)
                if e - 1 <= k or text[e - 1] != text[k]:
                    raise CleanError("CSS has a malformed url()")
                a0, a1, close = k + 1, e - 1, e
                while close < n and text[close] in _CSS_WS:
                    close += 1
                if close >= n or text[close] != ")":
                    raise CleanError("CSS has a malformed url()")
            else:
                close = text.find(")", k)
                if close < 0:
                    raise CleanError("CSS has a malformed url()")
                a0, a1 = k, close
            repl = on_arg(text[a0:a1].strip())
            if repl is not None:
                out.append(text[last:a0])
                out.append(repl)
                rest.append(text[last:a0])
                last = a1
            i = close + 1
            continue
        i += 1
    out.append(text[last:])
    rest.append(text[last:])
    if _DATA_RE.search("".join(rest)):
        raise CleanError("CSS has a data: reference that cannot be inspected")
    return "".join(out)


class _Embeds:
    """Cleans the data: images of one member with the SVG helpers; one budget for the whole book."""

    def __init__(self, name: str, policy: str, budget: zc.Budget, out: CleanOutcome) -> None:
        self.name, self.policy, self.budget, self.out = name, policy, budget, out

    def uri(self, uri: str) -> str | None:
        cleaned, notes = svg.clean_data_uris(uri, budget=self.budget, unknown_members=self.policy, whole=True)
        for r in notes.removed:
            note(self.out.removed, r)
        for lst, dst in ((notes.content_changed, self.out.content_changed), (notes.warnings, self.out.warnings),
                         (notes.kept_unclean, self.out.kept_unclean)):
            for item in lst:
                note(dst, "%s: %s" % (self.name, item))
        return cleaned

    def css(self, text: str) -> str:
        text, changed = svg.strip_css_comments(text)
        if changed:
            note(self.out.removed, C_COMMENTS)
        return _css_scan(text, lambda a: (self.uri(a) or "#") if a.lower().startswith("data:") else None)


def _check_css_text(name: str, o: str, m: str, policy: str, budgets: tuple) -> None:
    if svg.strip_css_comments(m)[1]:
        raise CleanError("%s still has CSS comments" % name)

    def rec(lst: list):
        def f(a: str):
            if a.lower().startswith("data:"):
                lst.append(a)
                return "\x00"
            if a == "#":
                lst.append(None)
                return "\x00"
            return None
        return f

    oe: list = []
    me: list = []
    os_ = _css_scan(svg.strip_css_comments(o)[0], rec(oe))
    ms = _css_scan(m, rec(me))
    if os_ != ms or len(oe) != len(me):
        raise CleanError("%s changed outside its embedded images" % name)
    for a, b in zip(oe, me):
        if a is None:
            if b is not None:
                raise CleanError("%s gained an embedded image" % name)
        elif b is None:
            svg.check_data_uris(a, None, whole=True, unknown_members=policy)
        else:
            svg.check_data_uris(a, b, whole=True, unknown_members=policy, budgets=budgets)


# ---------------------------------------------------------------- classification

def _rootfiles(container: bytes) -> set[str]:
    root = zc.parse_tree(container)
    if (root.uri, root.local) != (CONT_NS, "container"):
        raise CleanError("META-INF/container.xml is not an EPUB container document")
    paths = set()
    for rfs in _child(root, CONT_NS, "rootfiles"):
        for rf in _child(rfs, CONT_NS, "rootfile"):
            p = zc.get_attr(rf, "full-path")
            if p:
                paths.add(posixpath.normpath(p))
    return paths


def _listed(by: dict, roots: set[str]) -> set[str]:
    """Member names that the manifests of the package documents list."""
    names: set[str] = set()
    for r in roots:
        m = by.get(r)
        if m is None:
            raise CleanError("The package document %s named by the container is missing" % r)
        root = zc.parse_tree(m.data)
        if (root.uri, root.local) != (OPF_NS, "package"):
            raise CleanError("%s is not an EPUB package document" % r)
        base = posixpath.dirname(r)
        for man in _child(root, OPF_NS, "manifest"):
            for it in _child(man, OPF_NS, "item"):
                t = _target(base, zc.get_attr(it, "href") or "")
                if t:
                    names.add(t)
    return names


def _kind(name: str, data: bytes, roots: set[str], listed: set[str]) -> str:
    """A member the manifest does not list is never rewritten as a page or table of contents: it is "other"
    and follows the unknown-member policy (media are still cleaned)."""
    if _drop_reason(name):
        return "drop"
    if name == "META-INF/container.xml":
        return "container"
    if name in roots:
        return "opf"
    if name == _DISPLAY_OPTIONS:
        return "xml"
    low = name.lower()
    if name not in listed:
        return "other"
    if low.endswith(".ncx"):
        return "ncx"
    if low.endswith(_XHTML_EXT):
        return "xhtml"
    if low.endswith((".xml", ".smil", ".opf")):
        return "xml"
    if low.endswith(".css") and _css_ok(data):
        return "css"
    if data[:4] in _FONT_MAGIC:
        return "font"
    return "other"


def _only_obfuscation(data: bytes) -> bool:
    """True if encryption.xml names only font-obfuscation algorithms (and at least one)."""
    try:
        root = zc.parse_tree(data)
    except CleanError:
        return False
    algs: list[str | None] = []
    todo = [root]
    while todo:
        n = todo.pop()
        if n.local == "EncryptionMethod":
            algs.append(zc.get_attr(n, "Algorithm"))
        todo.extend(_nodes(n))
    return bool(algs) and all(a in _OBFUSCATION for a in algs)


def _open_epub(data: bytes, budget: zc.Budget):
    content = zc.read_zip(data, budget, 0)
    files = [m for m in content.members if not m.is_dir]
    by = {m.name: m for m in files}
    for n in by:
        if n.lower() in _REFUSED:
            if n.lower() == "meta-inf/encryption.xml" and _only_obfuscation(by[n].data):
                raise Unsupported("fonts scrambled with the book's identifier; not supported yet")
            raise Unsupported("The book is encrypted, signed or protected by DRM (%s); it is refused" % n)
    mt = by.get("mimetype")
    if mt is None or mt.data.strip() != MIMETYPE:
        raise CleanError("The file is not a valid EPUB (no mimetype member)")
    cont = by.get("META-INF/container.xml")
    if cont is None:
        raise CleanError("The EPUB has no META-INF/container.xml")
    roots = _rootfiles(cont.data)
    if not roots:
        raise CleanError("The EPUB container names no package document")
    return content, files, by, roots, _listed(by, roots)


# ---------------------------------------------------------------- public API

def clean_epub(data: bytes, *, unknown_members: str = "abort") -> CleanOutcome:
    try:
        return _clean(bytes(data), zc.check_policy(unknown_members))
    except MemoryError as exc:
        raise CleanError(zc.TOO_BIG) from exc


def check_equivalent_epub(original: bytes, cleaned: bytes, *, unknown_members: str = "abort") -> None:
    try:
        _check(bytes(original), bytes(cleaned), zc.check_policy(unknown_members))
    except MemoryError as exc:
        raise CleanError(zc.TOO_BIG) from exc


# ---------------------------------------------------------------- cleaner

def _clean(data: bytes, policy: str) -> CleanOutcome:
    budget = zc.Budget()
    content, files, _by, roots, listed = _open_epub(data, budget)
    out = CleanOutcome(data=b"")
    new_id = "urn:uuid:" + str(uuid.uuid4())   # one identifier for every package and table of contents
    results: dict[str, bytes | None] = {}
    late = []
    for m in files:
        if m.name == "mimetype":
            continue
        kind = _kind(m.name, m.data, roots, listed)
        if not m.data and kind not in ("container", "opf"):
            results[m.name] = m.data
        elif kind == "drop":
            note(out.removed, _drop_reason(m.name) or C_OS)
            results[m.name] = None
        elif kind == "opf":
            late.append(m)
        elif kind == "container":
            results[m.name] = _clean_container(m.data, out)
        elif kind == "ncx":
            results[m.name] = _clean_ncx(m.data, out, new_id)
        elif kind == "xhtml":
            results[m.name] = _clean_page(m.data, out, _Embeds(m.name, policy, budget, out))
        elif kind == "xml":
            results[m.name] = _clean_plain_xml(m.data, out)
        elif kind == "css":
            results[m.name] = _Embeds(m.name, policy, budget, out).css(m.data.decode("latin-1")).encode("latin-1")
        elif kind == "font":
            note(out.kept, K_FONTS)
            results[m.name] = m.data
        else:
            results[m.name] = zc.clean_member(m.name, m.data, policy, budget, 0, out)
    gone = {n for n, d in results.items() if d is None}
    for m in late:
        results[m.name] = _clean_opf(m.name, m.data, gone, out, new_id)
    items = [("mimetype", MIMETYPE, zipfile.ZIP_STORED)]
    for m in files:
        blob = results.get(m.name)
        if m.name != "mimetype" and blob is not None:
            items.append((m.name, blob, m.compress_type))
    if content.dirty:
        note(out.removed, "file times and attributes stored in the zip")
    if any(m.is_dir for m in content.members):
        note(out.removed, "empty folders")
    out.data = zc.write_zip(items)
    return out


def _note_markup(data: bytes, out: CleanOutcome) -> None:
    if _count_markup(data):
        note(out.removed, C_COMMENTS)


def _clean_plain_xml(data: bytes, out: CleanOutcome) -> bytes:
    _note_markup(data, out)
    body, dt = _split_doctype(data)
    return _emit(zc.parse_tree(body), dt)


def _clean_container(data: bytes, out: CleanOutcome) -> bytes:
    _note_markup(data, out)
    root = zc.parse_tree(data)
    if (root.uri, root.local) != (CONT_NS, "container"):
        raise CleanError("META-INF/container.xml is not an EPUB container document")
    keep = [c for c in root.children if not (isinstance(c, Node) and (c.uri, c.local) == (CONT_NS, "links"))]
    if len(keep) != len(root.children):
        note(out.removed, C_LINKS)
        root.children = keep
    return _emit(root)


def _clean_ncx(data: bytes, out: CleanOutcome, new_id: str) -> bytes:
    _note_markup(data, out)
    body, dt = _split_doctype(data)
    root = zc.parse_tree(body)
    if (root.uri, root.local) != (NCX_NS, "ncx"):
        raise CleanError("A table of contents (.ncx) is not an NCX document")
    keep = []
    for c in root.children:
        if isinstance(c, Node) and c.uri == NCX_NS and c.local == "docAuthor":
            note(out.removed, C_NCX)
            continue
        if isinstance(c, Node) and (c.uri, c.local) == (NCX_NS, "head"):
            heads = []
            for h in c.children:
                if isinstance(h, Node) and h.local == "meta" and (zc.get_attr(h, "name") or "").lower() in _NCX_META:
                    h.attrs = _only(h.attrs, {("", "name"), ("", "content")})
                    if (zc.get_attr(h, "name") or "").lower() == "dtb:uid":
                        h.attrs = [a if a[2] != "content" else (a[0], a[1], a[2], new_id) for a in h.attrs]
                    heads.append(h)
                elif isinstance(h, Node):
                    note(out.removed, C_NCX)
            c.children = heads
        keep.append(c)
    root.children = keep
    _prune_xmlns(root)
    return _emit(root, dt)


def _page_decider(emb: _Embeds):
    def decide(node: Node, seen: set[str]):
        if any(a[1] in _EDITOR_NS or (a[1] == zc.XMLNS_URI and a[3] in _EDITOR_NS) for a in node.attrs):
            node.attrs = [a for a in node.attrs if not (a[1] in _EDITOR_NS or (a[1] == zc.XMLNS_URI and a[3] in _EDITOR_NS))]
            seen.add(C_PAGES)
        if node.uri in _EDITOR_NS or (node.uri == SVG_NS and node.local == "metadata"):
            return ("drop", C_PAGES)
        if node.local == "meta" and node.uri in (XHTML_NS, "") and _meta_drops(
                zc.get_attr(node, "http-equiv"), zc.get_attr(node, "charset"), zc.get_attr(node, "name")):
            return ("drop", C_PAGES)
        attrs = []
        for a in node.attrs:
            q, u, loc, v = a
            if u == "" and loc == "style":
                attrs.append((q, u, loc, emb.css(v)))
            elif u != zc.XMLNS_URI and v.strip().lower().startswith("data:"):
                cleaned = emb.uri(v.strip())
                if cleaned is not None:
                    attrs.append((q, u, loc, cleaned))
            else:
                if loc == "srcset" and _DATA_RE.search(v):
                    raise CleanError("A srcset holds a data: image that cannot be inspected")
                attrs.append(a)
        node.attrs = attrs
        if node.local == "style":
            if not all(isinstance(c, str) for c in node.children):
                raise CleanError("A style element has child elements")
            if node.children:
                node.children = [emb.css("".join(node.children))]    # type: ignore[arg-type]
        return None
    return decide


def _meta_drops(http_equiv, charset, name) -> bool:
    return http_equiv is None and charset is None and (name or "").lower() != "viewport"


def _clean_page(data: bytes, out: CleanOutcome, emb: _Embeds) -> bytes:
    _note_markup(data, out)
    body, dt = _split_doctype(data)
    root = zc.parse_tree(body)
    seen = zc.edit_tree(root, _page_decider(emb))
    if C_PAGES in seen:
        note(out.removed, C_PAGES)
    return _emit(root, dt)


def _meta_category(node: Node) -> str:
    if node.uri == DC_NS and node.local in ("creator", "contributor", "publisher"):
        return C_PEOPLE
    if node.uri == DC_NS and node.local == "date":
        return C_DATES
    return C_DESC


def _clean_opf(name: str, data: bytes, gone: set[str], out: CleanOutcome, new_id: str) -> bytes:
    _note_markup(data, out)
    root = zc.parse_tree(data)
    if (root.uri, root.local) != (OPF_NS, "package"):
        raise CleanError("%s is not an EPUB package document" % name)
    uid = zc.get_attr(root, "unique-identifier")
    metas = _child(root, OPF_NS, "metadata")
    if len(metas) != 1:
        raise CleanError("%s must have exactly one metadata block" % name)
    base = posixpath.dirname(name)

    dropped_ids: set[str] = set()
    manifest_ids: set[str] = set()
    for man in _child(root, OPF_NS, "manifest"):
        keep: list = []
        for it in man.children:
            if isinstance(it, Node) and (it.uri, it.local) == (OPF_NS, "item"):
                tgt = _target(base, zc.get_attr(it, "href") or "")
                if tgt is not None and tgt in gone:
                    dropped_ids.add(zc.get_attr(it, "id") or "")
                    continue
                manifest_ids.add(zc.get_attr(it, "id") or "")
            keep.append(it)
        man.children = keep
    for sp in _child(root, OPF_NS, "spine"):
        sp.children = [c for c in sp.children
                       if not (isinstance(c, Node) and (c.uri, c.local) == (OPF_NS, "itemref")
                               and zc.get_attr(c, "idref") in dropped_ids)]

    found: set[str] = set()
    if not _filter_meta(metas[0], uid, manifest_ids, dropped_ids, found, out, new_id):
        raise CleanError("%s has no identifier named by unique-identifier" % name)
    note(out.removed, C_ID)
    _clean_collections(root, manifest_ids, dropped_ids, found, out)
    for f in sorted(found):
        note(out.removed, f)
    _prune_xmlns(root)
    return _emit(root)


def _clean_collections(node: Node, manifest_ids: set[str], dropped_ids: set[str], found: set[str],
                       out: CleanOutcome) -> None:
    """EPUB 3 <collection> blocks carry their own metadata: same whitelist, and no identifier at all."""
    for col in _child(node, OPF_NS, "collection"):
        for md in _child(col, OPF_NS, "metadata"):
            _filter_meta(md, None, manifest_ids, dropped_ids, found, out, "")
        _clean_collections(col, manifest_ids, dropped_ids, found, out)


def _filter_meta(meta: Node, uid: str | None, manifest_ids: set[str], dropped_ids: set[str], found: set[str],
                 out: CleanOutcome, new_id: str) -> bool:
    """Apply the metadata whitelist to one <metadata> block. Returns True if the identifier named by uid
    was found (and replaced by new_id)."""
    ref_ids = set(manifest_ids)
    for c in _nodes(meta):
        cid = zc.get_attr(c, "id")
        if c.uri == DC_NS and c.local in ("title", "language") and cid:
            ref_ids.add(cid)
    have_uid = False
    kept_children: list = []
    for c in _nodes(meta):
        key = (c.uri, c.local)
        if key in ((DC_NS, "title"), (DC_NS, "language")):
            c.attrs = _only(c.attrs, _DC_ATTRS)
            if c.local == "title":
                note(out.kept, K_TITLE)
            kept_children.append(c)
        elif key == (DC_NS, "identifier"):
            if uid and zc.get_attr(c, "id") == uid and not have_uid:
                c.attrs = _only(c.attrs, {("", "id")})
                c.children = [new_id]
                have_uid = True
                kept_children.append(c)
            else:
                found.add(C_IDS)
        elif key == (OPF_NS, "meta"):
            if _keep_meta(c, ref_ids, dropped_ids, found):
                kept_children.append(c)
        else:
            found.add(_meta_category(c))
    meta.children = kept_children
    return have_uid


def _keep_meta(c: Node, ref_ids: set[str], dropped_ids: set[str], found: set[str]) -> bool:
    name, prop = zc.get_attr(c, "name"), zc.get_attr(c, "property")
    if name is not None:
        if name.lower() in _META_NAMES and not (name.lower() == "cover" and zc.get_attr(c, "content") in dropped_ids):
            c.attrs = _only(c.attrs, {("", "name"), ("", "content")})
            return True
    elif prop is not None:
        refines = zc.get_attr(c, "refines")
        if prop == "dcterms:modified":
            if _text(c).strip() != FIXED_MODIFIED:
                found.add(C_MODIFIED)
            c.attrs = _only(c.attrs, {("", "property")})
            c.children = [FIXED_MODIFIED]
            return True
        if prop in _META_PROPS and (refines is None or refines.lstrip("#") in ref_ids):
            c.attrs = _only(c.attrs, _META_ATTRS)
            return True
    found.add(C_TAGS)
    return False


# ---------------------------------------------------------------- checker (independent of the cleaner)

def _check(original: bytes, cleaned: bytes, policy: str) -> None:
    ob, cb = zc.Budget(), zc.Budget()
    _oc, ofiles, orig, roots, listed = _open_epub(original, ob)
    cc = zc.read_zip(cleaned, cb, 0)
    zc.check_form(cleaned)
    if not sniff(cleaned):
        raise CleanError("Cleaned file is no longer an EPUB")
    infos = zipfile.ZipFile(io.BytesIO(cleaned)).infolist()
    if not infos or infos[0].filename != "mimetype" or infos[0].compress_type != zipfile.ZIP_STORED:
        raise CleanError("Cleaned EPUB does not start with a stored mimetype member")
    new = list(cc.members)
    if any(m.is_dir for m in new):
        raise CleanError("Cleaned EPUB contains folder entries")
    if new[0].data != MIMETYPE:
        raise CleanError("Cleaned mimetype differs")
    onames = [m.name for m in ofiles if m.name != "mimetype"]
    new_names = [m.name for m in new[1:]]
    zc.check_subsequence(onames, new_names)
    present = set(new_names)
    gone = {n for n in onames if n not in present}
    for n in new_names:
        if _drop_reason(n):
            raise CleanError("Cleaned EPUB still contains the metadata member %r" % n)
    for n in gone:
        if not _drop_reason(n) and policy != "omit":
            raise CleanError("Cleaned EPUB lost the member %r" % n)

    old_ids: list[str] = []
    new_ids: list[str] = []
    ncx_old: list[str] = []
    ncx_new: list[str] = []
    ident_blobs: list[bytes] = []
    for m in new[1:]:
        o = orig[m.name]
        if o.compress_type != m.compress_type:
            raise CleanError("Cleaned member %r changed its compression" % m.name)
        kind = _kind(m.name, o.data, roots, listed)
        if not o.data and kind not in ("container", "opf"):
            if m.data:
                raise CleanError("Cleaned member %r gained content" % m.name)
        elif kind == "container":
            _check_container(m.name, o.data, m.data)
        elif kind == "opf":
            old, new_id = _check_opf(m.name, o.data, m.data, gone)
            old_ids.append(old)
            new_ids.append(new_id)
            ident_blobs.append(m.data)
        elif kind == "ncx":
            ncx_old += _ncx_uids(o.data)
            ncx_new += _check_ncx(m.name, o.data, m.data)
            ident_blobs.append(m.data)
        elif kind == "xhtml":
            _check_page(m.name, o.data, m.data, policy, (ob, cb))
        elif kind == "xml":
            _check_xml(m.name, o.data, m.data)
        elif kind == "css":
            _check_css_text(m.name, o.data.decode("latin-1"), m.data.decode("latin-1"), policy, (ob, cb))
        elif kind == "font":
            if m.data != o.data:
                raise CleanError("Font %r was changed" % m.name)
        elif o.data == m.data and zc.sniff_blob(m.data) is None:
            continue    # unknown member kept by policy "keep"
        else:
            zc.check_blob(m.name, o.data, m.data, policy, ob, cb, 0)
    _check_identifier(old_ids + ncx_old, new_ids, ncx_new, ident_blobs)


def _check_identifier(old: list[str], new_ids: list[str], ncx_new: list[str], blobs: list[bytes]) -> None:
    """One new random identifier, the same in every package document and table of contents; the old
    ones are gone from them."""
    if len(set(new_ids)) != 1 or not _UUID_RE.match(new_ids[0]):
        raise CleanError("The book identifier was not replaced by one random identifier")
    if any(v != new_ids[0] for v in ncx_new):
        raise CleanError("The table of contents holds another identifier than the package")
    for o in set(old):
        if not o:
            continue
        if o in new_ids or o in ncx_new:
            raise CleanError("The old book identifier is still present")
        if len(o) >= 8 and any(o.encode("utf-8") in b for b in blobs):
            raise CleanError("The old book identifier is still present")


def _prepared(name: str, data: bytes) -> tuple[bytes, bytes | None]:
    body, dt = _split_doctype(data)
    if _count_markup(data):
        raise CleanError("%s still contains comments or processing instructions" % name)
    return body, dt


def _check_text_and_tags(name: str, o: bytes, m: bytes, skip, allow_gone) -> tuple[zc.Scan, zc.Scan]:
    ob, odt = _split_doctype(o)
    mb, mdt = _prepared(name, m)
    if odt != mdt:
        raise CleanError("%s changed its document type" % name)
    os_ = zc.scan_xml(ob, skip, {"meta"})
    ms = zc.scan_xml(mb, skip, {"meta"})
    if os_.text != ms.text:
        raise CleanError("The text of %s differs from the original" % name)
    if not ms.tags <= os_.tags or not all(allow_gone(t) for t in os_.tags - ms.tags):
        raise CleanError("%s changed its elements" % name)
    if ms.root != os_.root:
        raise CleanError("%s changed its root element" % name)
    return os_, ms


def _check_xml(name: str, o: bytes, m: bytes) -> None:
    os_, ms = _check_text_and_tags(name, o, m, None, lambda t: False)
    if os_.attrs != ms.attrs:
        raise CleanError("%s changed its attributes" % name)


def _page_skip(uri: str, local: str, _attrs) -> bool:
    return uri in _EDITOR_NS or (uri == SVG_NS and local == "metadata")


def _text_skip(uri: str, local: str, attrs) -> bool:
    """Text outside <style> elements (those are checked as CSS)."""
    return local == "style" or _page_skip(uri, local, attrs)


def _page_embeds(data: bytes) -> dict:
    """Embedded-image carriers of a page in document order: style attributes, attributes whose value is a
    data: URI, and style element text. Key: (element ordinal, attribute name or '#text')."""
    p = zc.make_parser("}")
    items: dict = {}
    st: dict = {"n": 0, "skip": 0, "style": None, "chars": []}

    def split(name: str) -> tuple[str, str]:
        u, _, loc = name.rpartition("}")
        return u, loc

    def start(name, attrs):
        if st["skip"]:
            st["skip"] += 1
            return
        if st["style"] is not None:
            raise CleanError("A style element has child elements")
        uri, loc = split(name)
        if _page_skip(uri, loc, attrs) or (loc == "meta" and uri in (XHTML_NS, "") and _meta_drops(
                attrs.get("http-equiv"), attrs.get("charset"), attrs.get("name"))):
            st["skip"] = 1
            return
        st["n"] += 1
        for k, v in attrs.items():
            u, loc2 = split(k)
            if (u, loc2) == ("", "style"):
                items[(st["n"], k)] = ("css", v)
            elif v.strip().lower().startswith("data:"):
                items[(st["n"], k)] = ("uri", v.strip())
            elif loc2 == "srcset" and _DATA_RE.search(v):
                raise CleanError("A srcset holds a data: image that cannot be inspected")
        if loc == "style":
            st["style"] = st["n"]
            st["chars"] = []

    def end(_name):
        if st["skip"]:
            st["skip"] -= 1
        elif st["style"] is not None:
            items[(st["style"], "#text")] = ("css", "".join(st["chars"]))
            st["style"] = None

    def chars(t):
        if st["style"] is not None and not st["skip"]:
            st["chars"].append(t)

    p.buffer_text = True
    p.StartElementHandler, p.EndElementHandler, p.CharacterDataHandler = start, end, chars
    zc._parse(p, data)
    return items


def _check_page(name: str, o: bytes, m: bytes, policy: str, budgets: tuple) -> None:
    _os, ms = _check_text_and_tags(name, o, m, _text_skip,
                                   lambda t: t[1] == "meta" or t[0] in _EDITOR_NS or t == (SVG_NS, "metadata"))
    if any(u in _EDITOR_NS for u, _l in ms.tags | ms.attrs):
        raise CleanError("%s still contains editor metadata" % name)
    for item in ms.items:
        d = dict(item)
        if "http-equiv" not in d and "charset" not in d and d.get("name", "").lower() != "viewport":
            raise CleanError("%s still contains a descriptive meta tag" % name)
    oi, mi = _page_embeds(_split_doctype(o)[0]), _page_embeds(_split_doctype(m)[0])
    if set(mi) - set(oi):
        raise CleanError("%s gained attributes or style text" % name)
    for key, (kind, val) in oi.items():
        if key not in mi:
            if kind != "uri":
                raise CleanError("%s lost the attribute %s" % (name, key[1]))
            svg.check_data_uris(val, None, whole=True, unknown_members=policy)   # an omitted image
            continue
        mkind, mval = mi[key]
        if kind != mkind:
            raise CleanError("%s changed the attribute %s" % (name, key[1]))
        if kind == "uri":
            svg.check_data_uris(val, mval, whole=True, unknown_members=policy, budgets=budgets)
        else:
            _check_css_text(name, val, mval, policy, budgets)


def _check_container(name: str, o: bytes, m: bytes) -> None:
    if _count_markup(m):
        raise CleanError("%s still contains comments" % name)
    os_ = zc.scan_xml(o, None, {"rootfile"})
    ms = zc.scan_xml(m, None, {"rootfile"})
    if (CONT_NS, "links") in ms.tags:
        raise CleanError("%s still links to container metadata" % name)
    if ms.root != os_.root or ms.text != os_.text or [i for i in ms.items if i not in os_.items]:
        raise CleanError("%s changed beyond the removal of links" % name)
    if not ms.items:
        raise CleanError("%s lost its package reference" % name)


def _ncx_uids(data: bytes) -> list[str]:
    body, _dt = _split_doctype(data)
    scan = zc.scan_xml(body, None, {"meta"})
    return [dict(i).get("content", "") for i in scan.items if dict(i).get("name", "").lower() == "dtb:uid"]


def _check_ncx(name: str, o: bytes, m: bytes) -> list[str]:
    """Returns the dtb:uid values of the cleaned file."""
    def skip(uri: str, local: str, _a) -> bool:
        return uri == NCX_NS and local == "docAuthor"

    if _count_markup(m):
        raise CleanError("%s still contains comments" % name)
    ob, odt = _split_doctype(o)
    mb, mdt = _split_doctype(m)
    if odt != mdt:
        raise CleanError("%s changed its document type" % name)
    os_ = zc.scan_xml(ob, skip, {"meta"})
    ms = zc.scan_xml(mb, skip, {"meta"})
    if (NCX_NS, "docAuthor") in ms.tags:
        raise CleanError("%s still names an author" % name)
    if os_.text != ms.text:
        raise CleanError("The text of %s differs from the original" % name)
    for item in ms.items:
        d = dict(item)
        if set(d) - {"name", "content"} or d.get("name", "").lower() not in _NCX_META:
            raise CleanError("%s still has a descriptive meta tag" % name)
    return _ncx_uids(m)


def _meta_blocks(root: Node):
    """(metadata node, is the package's own block) for the package and for every collection, nested ones too."""
    for md in _child(root, OPF_NS, "metadata"):
        yield md, True
    todo = _child(root, OPF_NS, "collection")
    while todo:
        col = todo.pop()
        for md in _child(col, OPF_NS, "metadata"):
            yield md, False
        todo.extend(_child(col, OPF_NS, "collection"))


def _check_meta_block(name: str, block: Node) -> None:
    for c in block.children:
        if isinstance(c, str):
            if c.strip():
                raise CleanError("%s has loose text in its metadata" % name)
            continue
        key = (c.uri, c.local)
        if key in ((DC_NS, "title"), (DC_NS, "language"), (DC_NS, "identifier")):
            continue
        if key == (OPF_NS, "meta"):
            mname, prop = zc.get_attr(c, "name"), zc.get_attr(c, "property")
            ok = (mname is not None and mname.lower() in _META_NAMES) or \
                 (prop is not None and (prop in _META_PROPS or (prop == "dcterms:modified"
                                                               and _text(c) == FIXED_MODIFIED)))
            if ok:
                continue
        raise CleanError("%s still holds the metadata element %s" % (name, c.qname))


def _rest(root: Node) -> tuple[str, set]:
    """Text and element names outside the package and collection metadata blocks."""
    texts: list[str] = []
    tags: set = set()

    def walk(n: Node) -> None:
        tags.add((n.uri, n.local))
        for c in n.children:
            if isinstance(c, str):
                texts.append(c)
            elif c.uri == OPF_NS and c.local == "metadata" and n.uri == OPF_NS and n.local in ("package", "collection"):
                continue
            else:
                walk(c)

    walk(root)
    return "".join("".join(texts).split()), tags


def _check_opf(name: str, o: bytes, m: bytes, gone: set[str]) -> tuple[str, str]:
    """Returns (old identifier, new identifier)."""
    if _count_markup(m):
        raise CleanError("%s still contains comments" % name)
    oroot, nroot = zc.parse_tree(o), zc.parse_tree(m)
    if (nroot.uri, nroot.local) != (OPF_NS, "package") or (oroot.uri, oroot.local) != (OPF_NS, "package"):
        raise CleanError("%s is not an EPUB package document" % name)
    uid = zc.get_attr(oroot, "unique-identifier")
    if zc.get_attr(nroot, "unique-identifier") != uid:
        raise CleanError("%s changed its unique identifier" % name)
    ometa, nmeta = _child(oroot, OPF_NS, "metadata")[0], _child(nroot, OPF_NS, "metadata")
    if len(nmeta) != 1:
        raise CleanError("%s lost its metadata block" % name)
    nmeta_node = nmeta[0]
    for block, own in _meta_blocks(nroot):
        _check_meta_block(name, block)
        if not own and _child(block, DC_NS, "identifier"):
            raise CleanError("%s still holds an identifier in a collection" % name)
    ids_new = _child(nmeta_node, DC_NS, "identifier")
    ids_old = [c for c in _child(ometa, DC_NS, "identifier") if zc.get_attr(c, "id") == uid]
    if len(ids_new) != 1 or zc.get_attr(ids_new[0], "id") != uid or not ids_old:
        raise CleanError("%s lost its book identifier" % name)
    old_id, new_id = _text(ids_old[0]), _text(ids_new[0])
    if not _UUID_RE.match(new_id):
        raise CleanError("%s does not hold a random book identifier" % name)
    for c in _nodes(nmeta_node):
        refines = (zc.get_attr(c, "refines") or "").lstrip("#")
        if refines == uid or any(a[2] == "scheme" for a in ids_new[0].attrs):
            raise CleanError("%s still describes the book identifier" % name)
    for local in ("title", "language"):
        if [_text(c) for c in _child(nmeta_node, DC_NS, local)] != [_text(c) for c in _child(ometa, DC_NS, local)]:
            raise CleanError("%s changed its %s" % (name, local))
    base = posixpath.dirname(name)
    _check_listed(name, oroot, nroot, base, gone)
    otext, otags = _rest(oroot)
    ntext, ntags = _rest(nroot)
    if otext != ntext or not ntags <= otags:
        raise CleanError("%s changed beyond its metadata" % name)
    return old_id, new_id


def _check_listed(name: str, oroot: Node, nroot: Node, base: str, gone: set[str]) -> None:
    def items(root: Node, group: str, tag: str) -> list[Node]:
        return [i for g in _child(root, OPF_NS, group) for i in _child(g, OPF_NS, tag)]

    def sig(node: Node) -> frozenset:
        return frozenset((a[2], a[3]) for a in node.attrs if a[1] != zc.XMLNS_URI)

    o_items = items(oroot, "manifest", "item")
    n_sigs = {sig(i) for i in items(nroot, "manifest", "item")}
    dropped = set()
    for i in o_items:
        if sig(i) in n_sigs:
            continue
        tgt = _target(base, zc.get_attr(i, "href") or "")
        if tgt is None or tgt not in gone:
            raise CleanError("%s lost the manifest entry %r" % (name, zc.get_attr(i, "href")))
        dropped.add(zc.get_attr(i, "id"))
    if {s for s in n_sigs} - {sig(i) for i in o_items}:
        raise CleanError("%s gained manifest entries" % name)
    o_spine = [(zc.get_attr(i, "idref"), sig(i)) for i in items(oroot, "spine", "itemref")]
    n_spine = [(zc.get_attr(i, "idref"), sig(i)) for i in items(nroot, "spine", "itemref")]
    it = iter(o_spine)
    for ref in n_spine:
        if not any(ref == o for o in it):
            raise CleanError("%s changed its reading order" % name)
    if len(o_spine) - len(n_spine) != sum(1 for r, _s in o_spine if r in dropped):
        raise CleanError("%s lost reading-order entries" % name)
