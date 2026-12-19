"""EPUB metadata cleaning (EPUB 2 and 3), built in-test."""
import io
import zipfile

import pytest

from shiva.metadata import CleanError, Unsupported, epub, office
from shiva.metadata import zipclean as zc

HDR = '<?xml version="1.0" encoding="UTF-8"?>\n'
CONTAINER = (HDR + '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
             '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
             '</rootfiles></container>')
XHTML_DOCTYPE = ('<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" '
                 '"http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd">')


@pytest.fixture(autouse=True)
def _lossless_images():
    with zc.jpeg_settings("lossless"):
        yield


def build(parts: dict, order=None, stored=("mimetype",), date=(2021, 5, 6, 7, 8, 9)) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.comment = b"zip comment Alice"
        for name in (order or list(parts)):
            data = parts[name]
            zi = zipfile.ZipInfo(name, date)
            zi.compress_type = zipfile.ZIP_STORED if name in stored else zipfile.ZIP_DEFLATED
            zi.extra = b"\x55\x54\x05\x00\x01\x00\x00\x00\x00"
            zf.writestr(zi, data if isinstance(data, bytes) else data.encode("utf-8"))
    return buf.getvalue()


def members(data: bytes) -> dict:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return {i.filename: zf.read(i) for i in zf.infolist()}


def jpeg_with_exif() -> bytes:
    from PIL import Image
    ex = Image.Exif()
    ex[0x010F] = "SecretCamMaker"
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (200, 10, 10)).save(buf, "JPEG", exif=ex)
    return buf.getvalue()


PAGE = (HDR + XHTML_DOCTYPE + '\n<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Chapter One</title>'
        '<!-- written with SecretEditor by Alice -->'
        '<meta name="generator" content="SecretEditor 9"/><meta name="viewport" content="width=600"/>'
        '<meta http-equiv="Content-Type" content="text/html; charset=utf-8"/></head>'
        '<body><p>Hello <b>reader</b></p><!-- todo: ask Bob --></body></html>')

OPF2 = (HDR + '<package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="bookid" '
        'xmlns:calibre="http://calibre.kovidgoyal.net/2009/metadata">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:opf="http://www.idpf.org/2007/opf">'
        '<dc:title>The Book</dc:title><dc:language>en</dc:language>'
        '<dc:identifier id="bookid" opf:scheme="UUID">urn:uuid:1234</dc:identifier>'
        '<dc:identifier opf:scheme="ISBN">9781234567890</dc:identifier>'
        '<dc:creator opf:file-as="Artist, Alice" opf:role="aut">Alice Artist</dc:creator>'
        '<dc:contributor>Bob Editor</dc:contributor><dc:publisher>SecretPub</dc:publisher>'
        '<dc:date>2020-02-02</dc:date><dc:rights>(c) Alice</dc:rights><dc:description>SecretBlurb</dc:description>'
        '<dc:subject>SecretSubject</dc:subject>'
        '<meta name="calibre:series" content="SecretSeries"/><meta name="calibre:timestamp" content="2020-02-02"/>'
        '<meta name="cover" content="cover-img"/></metadata>'
        '<manifest><item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
        '<item id="c1" href="ch1.xhtml" media-type="application/xhtml+xml"/>'
        '<item id="cover-img" href="images/cover.jpg" media-type="image/jpeg"/>'
        '<item id="css" href="style.css" media-type="text/css"/></manifest>'
        '<spine toc="ncx"><itemref idref="c1"/></spine></package>')

NCX = (HDR + '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1"><head>'
       '<meta name="dtb:uid" content="urn:uuid:1234"/><meta name="dtb:depth" content="1"/>'
       '<meta name="dtb:generator" content="SecretGen 1.0"/><meta name="calibre:x" content="y"/></head>'
       '<docTitle><text>The Book</text></docTitle><docAuthor><text>Alice Artist</text></docAuthor>'
       '<navMap><navPoint id="n1" playOrder="1"><navLabel><text>Chapter One</text></navLabel>'
       '<content src="ch1.xhtml"/></navPoint></navMap></ncx>')

CSS = b"/* made by SecretEditor */\nbody { font-family: serif; } .a:before { content: \"/* keep */\"; }\n"


def epub2_parts() -> dict:
    return {"mimetype": "application/epub+zip", "META-INF/container.xml": CONTAINER,
            "META-INF/calibre_bookmarks.txt": "bookmark", "META-INF/metadata.xml": "<m/>",
            "iTunesMetadata.plist": "<plist/>", "__MACOSX/._x": "junk",
            "OEBPS/content.opf": OPF2, "OEBPS/toc.ncx": NCX, "OEBPS/ch1.xhtml": PAGE,
            "OEBPS/images/cover.jpg": jpeg_with_exif(), "OEBPS/style.css": CSS}


OPF3 = (HDR + '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid" prefix="rendition: http://www.idpf.org/vocab/rendition/#">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        '<dc:identifier id="uid">urn:uuid:abcd</dc:identifier><dc:title id="t1">Third</dc:title>'
        '<dc:language>fr</dc:language><dc:creator id="c1">Carol Author</dc:creator>'
        '<meta property="dcterms:modified">2022-05-05T10:11:12Z</meta>'
        '<meta refines="#t1" property="title-type">main</meta><meta refines="#c1" property="role">aut</meta>'
        '<meta property="belongs-to-collection" id="s">SecretSeries</meta>'
        '<meta property="rendition:layout">pre-paginated</meta></metadata>'
        '<manifest><item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
        '<item id="p1" href="p1.xhtml" media-type="application/xhtml+xml"/>'
        '<item id="logo" href="logo.svg" media-type="image/svg+xml"/>'
        '<item id="f" href="f.otf" media-type="font/otf"/></manifest>'
        '<spine><itemref idref="p1"/><itemref idref="logo"/></spine></package>')


def epub3_parts(svg: bool = True) -> dict:
    parts = {"mimetype": "application/epub+zip", "META-INF/container.xml": CONTAINER,
             "OEBPS/content.opf": OPF3, "OEBPS/nav.xhtml": PAGE, "OEBPS/p1.xhtml": PAGE,
             "OEBPS/f.otf": b"OTTO" + b"\x00" * 40}
    if svg:
        parts["OEBPS/logo.svg"] = '<svg xmlns="http://www.w3.org/2000/svg"><metadata>SecretAuthor</metadata></svg>'
    return parts


def raw(data: bytes) -> bytes:
    return b"".join(members(data).values())


# ------------------------------------------------------------------ sniff

def test_sniff_and_office_does_not_claim_epub():
    src = build(epub2_parts())
    assert epub.sniff(src) is True
    assert office.sniff(src) is None
    assert epub.sniff(build({"mimetype": "application/zip", "a": "b"})) is False
    assert epub.sniff(build({"a": "b"})) is False
    assert epub.sniff(b"PK\x03\x04garbage") is False
    assert epub.sniff(b"not a zip") is False


# ------------------------------------------------------------------ EPUB 2

def test_epub2_cleaned_and_verified():
    src = build(epub2_parts())
    out = epub.clean_epub(src)
    epub.check_equivalent_epub(src, out.data)
    m = members(out.data)
    assert list(m)[0] == "mimetype" and m["mimetype"] == b"application/epub+zip"
    for gone in ("META-INF/calibre_bookmarks.txt", "META-INF/metadata.xml", "iTunesMetadata.plist", "__MACOSX/._x"):
        assert gone not in m
    blob = raw(out.data)
    for secret in (b"Alice", b"Bob", b"SecretPub", b"SecretBlurb", b"SecretSubject", b"SecretSeries", b"calibre",
                   b"SecretEditor", b"SecretGen", b"SecretCamMaker", b"9781234567890", b"ask Bob", b"2020-02-02"):
        assert secret not in blob, secret
    assert b"urn:uuid:1234" not in m["OEBPS/content.opf"] + m["OEBPS/toc.ncx"]
    assert b"The Book" in m["OEBPS/content.opf"]
    assert b'<dc:language>en</dc:language>' in m["OEBPS/content.opf"]
    assert b'name="cover"' in m["OEBPS/content.opf"] and b'href="ch1.xhtml"' in m["OEBPS/content.opf"]
    assert b'name="dtb:uid"' in m["OEBPS/toc.ncx"] and b"Chapter One" in m["OEBPS/toc.ncx"]
    page = m["OEBPS/ch1.xhtml"]
    assert page.split(b"\n")[1].startswith(b"<!DOCTYPE html PUBLIC")
    assert b"viewport" in page and b"Content-Type" in page and b"Hello <b>reader</b>" in page
    assert m["OEBPS/style.css"].count(b"/* keep */") == 1 and b"SecretEditor" not in m["OEBPS/style.css"]
    for r in (epub.C_PEOPLE, epub.C_DATES, epub.C_DESC, epub.C_TAGS, epub.C_IDS, epub.C_COMMENTS, epub.C_PAGES,
              epub.C_NCX, epub.C_OS, epub.C_BOOKMARKS, epub.C_APPLE, epub.C_CONTMETA):
        assert r in out.removed, r
    assert epub.K_TITLE in out.kept and epub.C_ID in out.removed
    assert not out.content_changed


def test_output_is_normalised_and_deterministic():
    src = build(epub2_parts())
    out = epub.clean_epub(src)
    with zipfile.ZipFile(io.BytesIO(out.data)) as zf:
        assert zf.comment == b""
        assert zf.infolist()[0].compress_type == zipfile.ZIP_STORED
        assert all(i.date_time == (1980, 1, 1, 0, 0, 0) and not i.extra for i in zf.infolist())
    again = epub.clean_epub(out.data)          # only the random identifier differs between runs
    epub.check_equivalent_epub(out.data, again.data)
    assert again.removed == [epub.C_ID]


def test_mimetype_not_first_is_moved_first():
    parts = epub2_parts()
    order = [n for n in parts if n != "mimetype"] + ["mimetype"]
    src = build(parts, order=order, stored=())
    assert epub.sniff(src)
    out = epub.clean_epub(src)
    assert list(members(out.data))[0] == "mimetype"
    epub.check_equivalent_epub(src, out.data)


# ------------------------------------------------------------------ EPUB 3

def test_epub3_metadata_whitelist():
    src = build(epub3_parts(svg=False).copy() | {"OEBPS/content.opf": OPF3.replace(
        '<item id="logo" href="logo.svg" media-type="image/svg+xml"/>', "").replace('<itemref idref="logo"/>', "")})
    out = epub.clean_epub(src)
    epub.check_equivalent_epub(src, out.data)
    opf = members(out.data)["OEBPS/content.opf"]
    assert b"Carol" not in opf and b"SecretSeries" not in opf and b"2022-05-05" not in opf
    assert b"1980-01-01T00:00:00Z" in opf and b"title-type" in opf and b"rendition:layout" in opf
    assert b'property="role"' not in opf
    assert epub.C_MODIFIED in out.removed
    assert epub.K_FONTS in out.kept and members(out.data)["OEBPS/f.otf"] == b"OTTO" + b"\x00" * 40


def test_unknown_member_policy_svg():
    src = build(epub3_parts())
    with pytest.raises(Unsupported):
        epub.clean_epub(src)
    out = epub.clean_epub(src, unknown_members="omit")
    epub.check_equivalent_epub(src, out.data, unknown_members="omit")
    m = members(out.data)
    assert "OEBPS/logo.svg" not in m and b"logo" not in m["OEBPS/content.opf"]
    assert b'idref="p1"' in m["OEBPS/content.opf"]
    assert out.content_changed
    kept = epub.clean_epub(src, unknown_members="keep")
    epub.check_equivalent_epub(src, kept.data, unknown_members="keep")
    assert members(kept.data)["OEBPS/logo.svg"] == epub3_parts()["OEBPS/logo.svg"].encode()
    assert "OEBPS/logo.svg" in kept.kept_unclean


# ------------------------------------------------------------------ refusals

@pytest.mark.parametrize("member", ["META-INF/encryption.xml", "META-INF/signatures.xml", "META-INF/rights.xml"])
def test_encrypted_signed_drm_refused(member):
    p = epub2_parts()
    p[member] = "<x/>"
    with pytest.raises(Unsupported):
        epub.clean_epub(build(p))


def test_encrypted_zip_member_refused():
    data = bytearray(build(epub2_parts()))
    i = data.rfind(b"PK\x01\x02")
    data[i + 8] |= 1
    with pytest.raises(CleanError, match="encrypted"):
        epub.clean_epub(bytes(data))


def test_traversal_and_limits(monkeypatch):
    for bad in ("../evil.xhtml", "/abs.xhtml", "a/../../b.xhtml", "C:/x.xhtml"):
        p = epub2_parts()
        p[bad] = "x"
        with pytest.raises(CleanError):
            epub.clean_epub(build(p))
    src = build(epub2_parts())
    monkeypatch.setattr(zc, "MAX_MEMBERS", 3)
    with pytest.raises(CleanError, match="too many"):
        epub.clean_epub(src)


def test_zip_bomb_refused():
    p = epub2_parts()
    p["OEBPS/zeros.bin"] = b"\0" * (30 * 1024 * 1024)
    with pytest.raises(CleanError, match="bomb"):
        epub.clean_epub(build(p), unknown_members="omit")


def test_structure_errors():
    p = epub2_parts()
    del p["META-INF/container.xml"]
    with pytest.raises(CleanError, match="container"):
        epub.clean_epub(build(p))
    p = epub2_parts()
    p["OEBPS/content.opf"] = OPF2.replace('unique-identifier="bookid"', 'unique-identifier="nope"')
    with pytest.raises(CleanError, match="unique-identifier"):
        epub.clean_epub(build(p))
    p = epub2_parts()
    p["mimetype"] = "application/zip"
    with pytest.raises(CleanError, match="not a valid EPUB"):
        epub.clean_epub(build(p))


def test_doctype_with_subset_and_entities_refused():
    p = epub2_parts()
    p["OEBPS/ch1.xhtml"] = HDR + '<!DOCTYPE html [<!ENTITY x "y">]><html xmlns="http://www.w3.org/1999/xhtml">&x;</html>'
    with pytest.raises(CleanError):
        epub.clean_epub(build(p))
    p["OEBPS/ch1.xhtml"] = HDR + XHTML_DOCTYPE + '<html xmlns="http://www.w3.org/1999/xhtml"><body>&nbsp;</body></html>'
    with pytest.raises(CleanError):
        epub.clean_epub(build(p))
    p["OEBPS/ch1.xhtml"] = "<html"
    with pytest.raises(CleanError):
        epub.clean_epub(build(p))


# ------------------------------------------------------------------ checker

def _rewrite(data: bytes, fn) -> bytes:
    m = members(data)
    fn(m)
    return zc.write_zip([(n, d, zipfile.ZIP_STORED if n == "mimetype" else zipfile.ZIP_DEFLATED)
                         for n, d in m.items()])


def test_checker_catches_tampering():
    src = build(epub2_parts())
    good = epub.clean_epub(src).data
    epub.check_equivalent_epub(src, good)

    def lose_text(m):
        m["OEBPS/ch1.xhtml"] = m["OEBPS/ch1.xhtml"].replace(b"reader", b"")
    with pytest.raises(CleanError, match="text"):
        epub.check_equivalent_epub(src, _rewrite(good, lose_text))

    def leftover(m):
        m["OEBPS/content.opf"] = m["OEBPS/content.opf"].replace(
            b"</metadata>", b'<dc:creator xmlns:dc="http://purl.org/dc/elements/1.1/">Alice</dc:creator></metadata>')
    with pytest.raises(CleanError, match="metadata element"):
        epub.check_equivalent_epub(src, _rewrite(good, leftover))

    def comment(m):
        m["OEBPS/ch1.xhtml"] = m["OEBPS/ch1.xhtml"].replace(b"<body>", b"<body><!-- secret -->")
    with pytest.raises(CleanError, match="comments"):
        epub.check_equivalent_epub(src, _rewrite(good, comment))

    def generator(m):
        m["OEBPS/ch1.xhtml"] = m["OEBPS/ch1.xhtml"].replace(b"<head>", b'<head><meta name="generator" content="x"/>')
    with pytest.raises(CleanError, match="meta"):
        epub.check_equivalent_epub(src, _rewrite(good, generator))

    def lost(m):
        del m["OEBPS/style.css"]
    with pytest.raises(CleanError, match="lost"):
        epub.check_equivalent_epub(src, _rewrite(good, lost))

    def ncx_author(m):
        m["OEBPS/toc.ncx"] = m["OEBPS/toc.ncx"].replace(b"</head>", b"</head><docAuthor><text>Alice</text></docAuthor>")
    with pytest.raises(CleanError):
        epub.check_equivalent_epub(src, _rewrite(good, ncx_author))

    def reorder(m):
        m2 = {"mimetype": m.pop("mimetype")}
        m.clear()
        m.update(m2)
    with pytest.raises(CleanError):
        epub.check_equivalent_epub(src, _rewrite(good, reorder))


def test_checker_requires_stored_mimetype_first():
    src = build(epub2_parts())
    good = epub.clean_epub(src).data
    deflated = zc.write_zip([(n, d, zipfile.ZIP_DEFLATED) for n, d in members(good).items()])
    with pytest.raises(CleanError, match="stored mimetype"):
        epub.check_equivalent_epub(src, deflated)
    order = list(members(good))
    swapped = zc.write_zip([(n, members(good)[n], zipfile.ZIP_STORED if n == "mimetype" else zipfile.ZIP_DEFLATED)
                            for n in order[1:] + order[:1]])
    with pytest.raises(CleanError):
        epub.check_equivalent_epub(src, swapped)


# ------------------------------------------------------------------ manifest, collections, identifier, DOCTYPE

def _uid_values(data: bytes) -> tuple[str, str]:
    import re
    m = members(data)
    opf = re.search(rb'<dc:identifier id="bookid">([^<]*)</dc:identifier>', m["OEBPS/content.opf"]).group(1)
    ncx = re.search(rb'name="dtb:uid"[^>]*content="([^"]*)"|content="([^"]*)"[^>]*name="dtb:uid"',
                    m["OEBPS/toc.ncx"])
    return opf.decode(), (ncx.group(1) or ncx.group(2)).decode()


def test_identifier_replaced_in_opf_and_ncx():
    p = epub2_parts()
    p["OEBPS/content.opf"] = p["OEBPS/content.opf"].replace(
        "</metadata>", '<meta refines="#bookid" property="identifier-type">SecretKind</meta></metadata>')
    src = build(p)
    a, b = epub.clean_epub(src), epub.clean_epub(src)
    opf, ncx = _uid_values(a.data)
    assert opf == ncx and opf.startswith("urn:uuid:") and opf != _uid_values(b.data)[0]
    blob = raw(a.data)
    assert b"urn:uuid:1234" not in blob and b"SecretKind" not in blob and b"scheme" not in blob
    assert epub.C_ID in a.removed and not any("identifier" in k for k in a.kept)
    epub.check_equivalent_epub(src, a.data)


def test_checker_identifier_rules():
    src = build(epub2_parts())
    good = epub.clean_epub(src).data

    def old_back(m):
        m["OEBPS/content.opf"] = m["OEBPS/content.opf"].replace(_uid_values(good)[0].encode(), b"urn:uuid:1234")
    with pytest.raises(CleanError, match="identifier"):
        epub.check_equivalent_epub(src, _rewrite(good, old_back))

    def ncx_differs(m):
        m["OEBPS/toc.ncx"] = m["OEBPS/toc.ncx"].replace(_uid_values(good)[1].encode(), b"urn:uuid:" + b"0" * 8 + b"-0000-0000-0000-" + b"0" * 12)
    with pytest.raises(CleanError, match="another identifier"):
        epub.check_equivalent_epub(src, _rewrite(good, ncx_differs))

    def not_random(m):
        m["OEBPS/content.opf"] = m["OEBPS/content.opf"].replace(_uid_values(good)[0].encode(), b"my-book")
    with pytest.raises(CleanError):
        epub.check_equivalent_epub(src, _rewrite(good, not_random))


def test_unlisted_members_follow_policy():
    p = epub2_parts()
    p["META-INF/watermark.xml"] = "<buyer>jdoe@example.com</buyer>"
    p["OEBPS/hidden.xhtml"] = '<html xmlns="http://www.w3.org/1999/xhtml"><body>Licensed to jdoe@example.com</body></html>'
    src = build(p)
    with pytest.raises(Unsupported):
        epub.clean_epub(src)
    out = epub.clean_epub(src, unknown_members="omit")
    epub.check_equivalent_epub(src, out.data, unknown_members="omit")
    assert b"jdoe" not in raw(out.data)
    kept = epub.clean_epub(src, unknown_members="keep")
    assert {"META-INF/watermark.xml", "OEBPS/hidden.xhtml"} <= set(kept.kept_unclean)
    p2 = epub2_parts()
    p2["META-INF/com.apple.ibooks.display-options.xml"] = HDR + "<display_options><platform name='*'/></display_options>"
    epub.clean_epub(build(p2))      # the one known display file needs no policy


def test_collection_metadata_filtered_and_checked():
    p = epub3_parts(svg=False)
    p["OEBPS/content.opf"] = OPF3.replace(
        '<item id="logo" href="logo.svg" media-type="image/svg+xml"/>', "").replace('<itemref idref="logo"/>', "").replace(
        "</package>", '<collection role="series"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        '<dc:title>Series Name</dc:title><dc:creator>CollectionAuthorJane</dc:creator><dc:identifier>SeriesId</dc:identifier>'
        '</metadata></collection></package>')
    src = build(p)
    out = epub.clean_epub(src)
    opf = members(out.data)["OEBPS/content.opf"]
    assert b"CollectionAuthorJane" not in opf and b"SeriesId" not in opf and b"Series Name" in opf
    epub.check_equivalent_epub(src, out.data)

    def leak(m):
        m["OEBPS/content.opf"] = m["OEBPS/content.opf"].replace(
            b"</metadata></collection>", b"<dc:creator>Jane</dc:creator></metadata></collection>")
    with pytest.raises(CleanError, match="metadata element"):
        epub.check_equivalent_epub(src, _rewrite(out.data, leak))


def test_sigil_ncx_doctype_kept():
    ncx = NCX.replace(HDR, HDR + '<!DOCTYPE ncx PUBLIC "-//NISO//DTD ncx 2005-1//EN" '
                      '"http://www.daisy.org/z3986/2005/ncx-2005-1.dtd">\n', 1)
    p = epub2_parts()
    p["OEBPS/toc.ncx"] = ncx
    src = build(p)
    out = epub.clean_epub(src)
    epub.check_equivalent_epub(src, out.data)
    assert b"<!DOCTYPE ncx PUBLIC" in members(out.data)["OEBPS/toc.ncx"]
    p["OEBPS/toc.ncx"] = ncx.replace('2005-1.dtd">', '2005-1.dtd" [<!ENTITY x "y">]>')
    with pytest.raises(CleanError):
        epub.clean_epub(build(p))


ENC_NS = 'xmlns="urn:oasis:names:tc:opendocument:xmlns:container" xmlns:enc="http://www.w3.org/2001/04/xmlenc#"'


def test_font_obfuscation_has_its_own_refusal():
    def enc(alg):
        return (HDR + '<encryption %s><enc:EncryptedData><enc:EncryptionMethod Algorithm="%s"/>'
                '</enc:EncryptedData></encryption>' % (ENC_NS, alg))
    for alg in ("http://www.idpf.org/2008/embedding", "http://ns.adobe.com/pdf/enc#RC"):
        p = epub2_parts()
        p["META-INF/encryption.xml"] = enc(alg)
        with pytest.raises(Unsupported, match="fonts scrambled with the book's identifier; not supported yet"):
            epub.clean_epub(build(p))
    p = epub2_parts()
    p["META-INF/encryption.xml"] = enc("http://www.w3.org/2001/04/xmlenc#aes128-cbc")
    with pytest.raises(Unsupported, match="DRM"):
        epub.clean_epub(build(p))


def test_sniff_reads_at_most_a_small_mimetype():
    big = build({"mimetype": "application/epub+zip" + " " * 100, "a": "b"})
    assert epub.sniff(big) is False
    assert epub.sniff(build({"mimetype": "application/epub+zip\n", "a": "b"})) is True


# ------------------------------------------------------------------ data: images in pages and CSS

def _jpeg_artist() -> bytes:
    from PIL import Image
    ex = Image.Exif()
    ex[0x013B] = "ArtistZed"
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (9, 9, 200)).save(buf, "JPEG", exif=ex)
    return buf.getvalue()


def _b64(raw: bytes, mime: str = "image/jpeg") -> str:
    import base64
    return "data:%s;base64,%s" % (mime, base64.b64encode(raw).decode("ascii"))


def _data_book(page_body: str, css: str = "body{}") -> bytes:
    p = epub2_parts()
    p["OEBPS/ch1.xhtml"] = (HDR + '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>T</title>'
                            '<style>/* c */ .x { background: url("%s") }</style></head><body>%s</body></html>'
                            % (_b64(_jpeg_artist()), page_body))
    p["OEBPS/style.css"] = css
    return build(p)


def test_data_images_cleaned_in_img_style_attr_style_element_and_css():
    uri = _b64(_jpeg_artist())
    src = _data_book('<img src="%s" alt="a"/><p style="background:url(%s)">hi</p>' % (uri, uri),
                     css='/* x */ a { background: url(%s) } b { background: url(images/bg.png) }' % uri)
    out = epub.clean_epub(src)
    epub.check_equivalent_epub(src, out.data)
    blob = raw(out.data)
    import base64
    import re
    for b in re.findall(rb"base64,([A-Za-z0-9+/=]+)", blob):
        assert b"ArtistZed" not in base64.b64decode(b)
    assert b"url(images/bg.png)" in members(out.data)["OEBPS/style.css"]
    assert b"embedded image metadata" in b"".join(s.encode() for s in out.removed)


def test_data_image_checker_catches_untouched_payload():
    uri = _b64(_jpeg_artist())
    src = _data_book('<img src="%s"/>' % uri)
    good = epub.clean_epub(src).data

    def revert(m):
        m["OEBPS/ch1.xhtml"] = m["OEBPS/ch1.xhtml"].replace(
            m["OEBPS/ch1.xhtml"].split(b'img src="')[1].split(b'"')[0], uri.encode())
    with pytest.raises(CleanError):
        epub.check_equivalent_epub(src, _rewrite(good, revert))

    def css_back(m):
        m["OEBPS/style.css"] = ("a{background:url(%s)}" % uri).encode()
    with pytest.raises(CleanError):
        epub.check_equivalent_epub(_data_book("<p/>", css="a{background:url(%s)}" % uri), _rewrite(
            epub.clean_epub(_data_book("<p/>", css="a{background:url(%s)}" % uri)).data, css_back))


def test_unknown_data_payload_policy():
    weird = "data:application/x-weird;base64,AAAA"
    src = _data_book('<img src="%s"/>' % weird, css="a{background:url(%s)}" % weird)
    with pytest.raises(Unsupported):
        epub.clean_epub(src)
    om = epub.clean_epub(src, unknown_members="omit")
    epub.check_equivalent_epub(src, om.data, unknown_members="omit")
    assert b"x-weird" not in raw(om.data) and om.content_changed
    kp = epub.clean_epub(src, unknown_members="keep")
    epub.check_equivalent_epub(src, kp.data, unknown_members="keep")
    assert b"x-weird" in raw(kp.data) and kp.kept_unclean


def test_malformed_and_uninspectable_data_refused():
    for body in ('<img src="data:image/png;base64,@@@@"/>', '<img src="data:image/png"/>',
                 '<img srcset="data:image/png;base64,AAAA 1x"/>'):
        with pytest.raises(CleanError):
            epub.clean_epub(_data_book(body))
    for css in ('a{background:url("data:image/png;base64,@@@")}', 'a{content:"data:image/png;base64,AAAA"}',
                'a{background:url(data:image/png;base64,AAAA'):
        with pytest.raises(CleanError):
            epub.clean_epub(_data_book("<p/>", css=css))
    epub.clean_epub(_data_book("<p>metadata: kept</p>", css='a{content:"metadata:x"}'))
