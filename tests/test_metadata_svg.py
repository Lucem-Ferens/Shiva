"""Tests for shiva.metadata.svg. All inputs are built in the test."""
from __future__ import annotations

import base64
import gzip
import io
import re
import time
import urllib.parse

import pytest

from shiva.metadata import ARCHIVE_MEMBER, CleanError, Unsupported
from shiva.metadata import svg
from shiva.metadata.svg import check_equivalent_svg, clean_svg, sniff

NS = 'xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"'
INK = ('xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
       'xmlns:sodipodi="http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd"')
RDF = ('xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:dc="http://purl.org/dc/elements/1.1/" '
       'xmlns:cc="http://creativecommons.org/ns#"')
BODY = '<rect x="1" y="2" width="30" height="40" fill="red"/><path d="M0 0L5 5"/>'


def _svg(body=BODY, extra_ns="", attrs="", head=""):
    return ('<?xml version="1.0" encoding="UTF-8"?>\n%s<svg %s %s %s>%s</svg>' % (head, NS, extra_ns, attrs, body)).encode()


def _clean(data, **kw):
    out = clean_svg(data, **kw)
    check_equivalent_svg(data, out.data, **kw)
    return out


def _text(out):
    return out.data.decode("utf-8")


def test_sniff():
    assert sniff(_svg())
    assert sniff(b'<svg xmlns="http://www.w3.org/2000/svg"/>')
    assert sniff(b"\xef\xbb\xbf" + _svg())
    assert sniff(_svg().decode().encode("utf-16"))
    assert sniff(b'<!-- c --><!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "http://x/svg11.dtd"><svg/>')
    assert not sniff(b"<html><body><svg/></body></html>")
    assert not sniff(b"\x89PNG\r\n\x1a\n")
    assert not sniff(b"")


def test_clean_plain_svg_is_stable():
    out = _clean(_svg())
    assert out.removed == [] and out.lossless
    again = clean_svg(out.data)
    assert again.data == out.data


def test_inkscape_metadata_and_namedview_removed():
    body = ('<sodipodi:namedview id="nv" inkscape:document-units="mm" inkscape:current-layer="layer1"/>'
            '<metadata id="m"><rdf:RDF><cc:Work rdf:about=""><dc:creator><cc:Agent><dc:title>Jane Doe</dc:title>'
            '</cc:Agent></dc:creator></cc:Work></rdf:RDF></metadata>'
            '<g inkscape:label="Secret layer" inkscape:groupmode="layer" id="layer1">' + BODY + '</g>')
    data = _svg(body, INK + " " + RDF,
                'inkscape:version="1.2" sodipodi:docname="C-Users-jane-Desktop-plan.svg" '
                'inkscape:export-filename="C:\\Users\\jane\\out.png"')
    out = _clean(data)
    text = _text(out)
    for needle in ("inkscape", "sodipodi", "Jane", "rdf", "dc:", "metadata", "docname", "Secret layer", "jane"):
        assert needle not in text
    assert "<rect" in text and 'id="layer1"' in text
    assert {"Inkscape data", "metadata element"} <= set(out.removed)
    assert out.lossless


def test_illustrator_wrapper_and_adobe_namespaces_removed():
    body = ('<switch><foreignObject requiredExtensions="http://ns.adobe.com/AdobeIllustrator/10.0/" x="0" y="0" '
            'width="1" height="1"><i:pgfRef xlink:href="#adobe_illustrator_pgf"/></foreignObject>'
            '<g i:extraneous="self">' + BODY + '</g></switch>'
            '<i:pgf id="adobe_illustrator_pgf"><![CDATA[AAAABASE64SECRET]]></i:pgf>')
    data = _svg(body, 'xmlns:i="http://ns.adobe.com/AdobeIllustrator/10.0/" xmlns:x="http://ns.adobe.com/Extensibility/1.0/"',
                'x:foo="1"', head="<!-- Generator: Adobe Illustrator 24.0.0 -->\n")
    out = _clean(data)
    text = _text(out)
    assert "adobe" not in text.lower() and "SECRET" not in text and "Generator" not in text and "i:" not in text
    assert "<switch>" in text and "<rect" in text
    assert "Adobe data" in out.removed and "XML comments" in out.removed


def test_sketch_figma_affinity_and_other_namespaces():
    data = _svg('<g serif:id="Layer 1" sketch:type="MSPage" data-name="Layer_1" data-figma-node-id="9:9">' + BODY +
                '</g><other:thing>x</other:thing>',
                'xmlns:serif="http://www.serif.com/" xmlns:sketch="http://www.bohemiancoding.com/sketch/ns" '
                'xmlns:other="http://example.invalid/ns"')
    out = _clean(data)
    text = _text(out)
    for needle in ("serif", "sketch", "data-name", "data-figma", "other", "Layer 1"):
        assert needle not in text
    assert {"Affinity data", "Sketch data", "custom data-* attributes", "data from other XML extensions"} <= set(out.removed)


def test_comments_and_processing_instructions_removed():
    data = _svg("<!-- by jane --><?php secret ?>" + BODY)
    out = _clean(data)
    assert "jane" not in _text(out) and "php" not in _text(out)
    assert {"XML comments", "processing instructions"} <= set(out.removed)


def test_generator_desc_removed_but_title_and_desc_kept_by_default():
    out = _clean(_svg("<title>My logo</title><desc>Created with Sketch.</desc>" + BODY))
    assert "Created with" not in _text(out) and "My logo" in _text(out)
    assert "generator note" in out.removed and "title and description text" in out.kept
    out = _clean(_svg("<title>My logo</title><desc>A red box</desc>" + BODY))
    assert "A red box" in _text(out) and out.lossless


def test_drop_title_desc_is_a_content_change():
    data = _svg("<title>My logo</title><desc>A red box</desc>" + BODY)
    out = _clean(data, drop_title_desc=True)
    assert "My logo" not in _text(out) and "A red box" not in _text(out)
    assert out.content_changed and not out.lossless


def test_doctype_without_internal_subset_is_dropped_and_not_fetched():
    data = (b'<?xml version="1.0"?><!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" '
            b'"http://127.0.0.1:9/never-fetched.dtd">' + _svg().split(b"\n", 1)[1])
    out = _clean(data)
    assert b"DOCTYPE" not in out.data and "DOCTYPE declaration" in out.removed
    data = b'<!DOCTYPE svg SYSTEM "file:///nonexistent/etc/passwd">' + _svg().split(b"\n", 1)[1]
    assert b"DOCTYPE" not in _clean(data).data


def test_text_style_and_internal_references_are_kept():
    body = ('<defs><linearGradient id="g"/></defs><style>.a{fill:url(#g)}</style>'
            '<text class="a" xml:space="preserve">hi  there</text><use xlink:href="#g"/><use href="#g"/>')
    out = _clean(_svg(body, attrs='style="fill:url(#g)"'))
    text = _text(out)
    assert "hi  there" in text and 'xlink:href="#g"' in text and "url(#g)" in text


def _uri(raw, mime="image/png"):
    return "data:%s;base64,%s" % (mime, base64.b64encode(raw).decode())


def _png_exif():
    from PIL import Image
    im = Image.new("RGB", (8, 8), (10, 20, 30))
    ex = Image.Exif()
    ex[0x010F] = "SecretMaker"
    buf = io.BytesIO()
    im.save(buf, "PNG", exif=ex)
    assert b"SecretMaker" in buf.getvalue()
    return buf.getvalue()


def _jpeg_exif():
    from PIL import Image
    im = Image.new("RGB", (16, 16), (200, 20, 30))
    ex = Image.Exif()
    ex[0x010F] = "SecretMaker"
    buf = io.BytesIO()
    im.save(buf, "JPEG", exif=ex)
    assert b"SecretMaker" in buf.getvalue()
    return buf.getvalue()


def _payloads(data):
    return [base64.b64decode(m) for m in re.findall(rb"base64,([A-Za-z0-9+/=]+)", data)]


@pytest.mark.parametrize("make,mime", [(_png_exif, "image/png"), (_jpeg_exif, "image/jpeg")])
def test_embedded_raster_metadata_is_cleaned(make, mime):
    pytest.importorskip("PIL")
    raw = make()
    data = _svg('<image xlink:href="%s" width="1" height="1"/><rect style="fill:url(%s)"/>' % (_uri(raw, mime), _uri(raw, mime)))
    out = _clean(data)
    assert b"SecretMaker" not in out.data
    assert all(b"SecretMaker" not in p for p in _payloads(out.data)) and len(_payloads(out.data)) == 2
    assert "embedded image metadata" in out.removed and not out.kept_unclean


def test_embedded_image_in_style_text_is_cleaned():
    pytest.importorskip("PIL")
    out = _clean(_svg("<style>.a{background:url(%s)}</style>" % _uri(_png_exif())))
    assert b"SecretMaker" not in out.data and "embedded image metadata" in out.removed


def test_embedded_svg_is_cleaned_recursively_and_depth_capped():
    inner = _svg(BODY, INK, 'inkscape:version="1"')
    outer = _svg('<image href="%s"/>' % _uri(inner, "image/svg+xml"))
    out = _clean(outer)
    (payload,) = _payloads(out.data)
    assert b"inkscape" not in payload and b"<rect" in payload
    assert any(r.startswith("embedded file") for r in out.removed)
    deep = inner
    for _ in range(svg._MAX_NESTED + 1):
        deep = _svg('<image href="%s"/>' % _uri(deep, "image/svg+xml"))
    with pytest.raises(Unsupported, match="nested"):
        clean_svg(deep)


def test_percent_encoded_embedded_svg():
    inner = _svg(BODY, INK).decode().replace("\n", " ")
    out = _clean(_svg('<image href="data:image/svg+xml;utf8,%s"/>' % urllib.parse.quote(inner)))
    assert b"inkscape" not in b"".join(_payloads(out.data))


def test_unknown_embedded_payload_policies():
    data = _svg('<image href="%s"/><rect width="1" height="1"/>' % _uri(b"\x00\x01 not an image", "application/octet-stream"))
    with pytest.raises(Unsupported) as ei:
        clean_svg(data)
    assert ei.value.code == ARCHIVE_MEMBER
    omit = _clean(data, unknown_members="omit")
    assert b"href" not in omit.data and omit.content_changed and not omit.lossless
    keep = _clean(data, unknown_members="keep")
    assert keep.kept_unclean and keep.warnings and b"base64," in keep.data
    with pytest.raises(CleanError):  # the checker follows the same policy
        check_equivalent_svg(data, keep.data)
    with pytest.raises(ValueError):
        clean_svg(data, unknown_members="bogus")


def test_malformed_data_uri_is_refused():
    for bad in ("data:image/png;base64,@@@@", "data:image/png;base64"):
        with pytest.raises(CleanError):
            clean_svg(_svg('<image href="%s"/>' % bad))


def test_checker_detects_embedded_image_tampering():
    pytest.importorskip("PIL")
    from PIL import Image
    orig = _svg('<image href="%s"/>' % _uri(_png_exif()))
    good = clean_svg(orig).data
    check_equivalent_svg(orig, good)
    other = io.BytesIO()
    Image.new("RGB", (8, 8), (0, 0, 0)).save(other, "PNG")
    with pytest.raises(CleanError):
        check_equivalent_svg(orig, _svg('<image href="%s"/>' % _uri(other.getvalue())))
    with pytest.raises(CleanError):  # metadata still inside the payload
        check_equivalent_svg(orig, orig)


def test_utf16_input_is_converted_to_utf8():
    data = _svg('<text>caf\u00e9 \u4e2d</text>').decode().replace('encoding="UTF-8"', 'encoding="UTF-16"').encode("utf-16")
    out = _clean(data)
    assert "caf\u00e9 \u4e2d" in _text(out)


@pytest.mark.parametrize("body,attrs", [
    ("<script>alert(1)</script>", ""),
    ('<script xlink:href="x.js"/>', ""),
    (BODY, 'onload="alert(1)"'),
    ('<rect onclick="x()" width="1" height="1"/>', ""),
    ("<foreignObject width='1' height='1'><p xmlns='http://www.w3.org/1999/xhtml'>hi</p></foreignObject>", ""),
    ('<image xlink:href="http://example.invalid/a.png"/>', ""),
    ('<image href="file:///C:/secret.png"/>', ""),
    ('<a href="https://example.invalid/">x</a>', ""),
    ('<use xlink:href="other.svg#a"/>', ""),
    ('<rect fill="url(http://example.invalid/x.svg#a)"/>', ""),
    ("<style>@import url(http://example.invalid/a.css);</style>", ""),
    ("<style>@import 'a.css';</style>", ""),
    ('<rect style="fill:url(\'file:///x\')"/>', ""),
])
def test_refusals(body, attrs):
    with pytest.raises(Unsupported):
        clean_svg(_svg(body, attrs=attrs))


def test_xml_stylesheet_is_refused():
    with pytest.raises(Unsupported):
        clean_svg(_svg(head='<?xml-stylesheet href="style.css" type="text/css"?>'))


def test_svgz_is_refused():
    with pytest.raises(Unsupported, match="SVGZ"):
        clean_svg(gzip.compress(_svg()))


def test_not_svg_and_malformed():
    with pytest.raises(Unsupported):
        clean_svg(b'<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"/>')
    with pytest.raises(Unsupported):
        clean_svg(b"<svg/>")  # root without the SVG namespace
    with pytest.raises(CleanError):
        clean_svg(_svg()[:-8])
    with pytest.raises(CleanError):
        clean_svg(b"")
    with pytest.raises(CleanError):
        clean_svg(_svg('<rect q:a="1"/>'))  # undeclared prefix
    with pytest.raises(CleanError):
        clean_svg(b"<svg xmlns='http://www.w3.org/2000/svg'>\xff\xfe</svg>")  # undeclared non-UTF-8 bytes


def test_billion_laughs_is_refused_without_expansion():
    lol = ('<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">'
           '<!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;"><!ENTITY d "&c;&c;&c;&c;&c;&c;&c;&c;&c;&c;">]>'
           '<svg xmlns="http://www.w3.org/2000/svg"><text>&d;</text></svg>').encode()
    with pytest.raises(CleanError):
        clean_svg(lol)


def test_external_entity_is_refused(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP-SECRET", encoding="utf-8", newline="")
    for decl in ('<!ENTITY x SYSTEM "%s">' % secret.as_uri(), '<!ENTITY % p SYSTEM "http://127.0.0.1:9/x.dtd"> %p;',
                 '<!ENTITY x PUBLIC "-//X//" "http://127.0.0.1:9/x">'):
        data = ('<?xml version="1.0"?><!DOCTYPE svg [%s]><svg xmlns="http://www.w3.org/2000/svg"><text>&x;</text>'
                '</svg>' % decl).encode()
        with pytest.raises(CleanError) as ei:
            clean_svg(data)
        assert "TOP-SECRET" not in str(ei.value)


def test_internal_subset_without_entities_is_refused():
    with pytest.raises(Unsupported):
        clean_svg(b'<!DOCTYPE svg [<!ELEMENT svg ANY>]><svg xmlns="http://www.w3.org/2000/svg"/>')


def test_deep_nesting_is_refused():
    n = svg._MAX_DEPTH + 5
    data = _svg("<g>" * n + "</g>" * n)
    with pytest.raises(CleanError, match="nested"):
        clean_svg(data)
    ok = svg._MAX_DEPTH - 5
    _clean(_svg("<g>" * ok + "</g>" * ok))


def test_size_and_node_limits(monkeypatch):
    monkeypatch.setattr(svg, "_MAX_BYTES", 100)
    with pytest.raises(CleanError):
        clean_svg(_svg())
    monkeypatch.setattr(svg, "_MAX_BYTES", 10_000_000)
    monkeypatch.setattr(svg, "_MAX_NODES", 5)
    with pytest.raises(CleanError, match="too many"):
        clean_svg(_svg("<g/>" * 10))


# ---------------------------------------------------------------- checker

def test_checker_detects_leftovers_and_changes():
    orig = _svg(BODY, INK, 'inkscape:version="1"')
    good = clean_svg(orig).data
    check_equivalent_svg(orig, good)
    with pytest.raises(CleanError):  # removed namespace attribute still present
        check_equivalent_svg(orig, orig)
    with pytest.raises(CleanError):  # declaration still present
        check_equivalent_svg(orig, good.replace(b"<svg ", b'<svg xmlns:inkscape="http://www.inkscape.org/x" '))
    with pytest.raises(CleanError):  # rendered content changed
        check_equivalent_svg(orig, good.replace(b'fill="red"', b'fill="blue"'))
    with pytest.raises(CleanError):  # element lost
        check_equivalent_svg(orig, good.replace(b'<path d="M0 0L5 5"/>', b""))
    with pytest.raises(CleanError):  # comment left behind
        check_equivalent_svg(orig, good.replace(b"<rect", b"<!--c--><rect"))
    with pytest.raises(CleanError):  # metadata element left
        check_equivalent_svg(orig, good.replace(b"<rect", b"<metadata/><rect"))
    with pytest.raises(CleanError):  # text changed
        check_equivalent_svg(_svg("<text>a</text>"), _svg("<text>b</text>"))


def test_checker_title_desc_flag():
    orig = _svg("<title>T</title>" + BODY)
    out = clean_svg(orig, drop_title_desc=True).data
    check_equivalent_svg(orig, out, drop_title_desc=True)
    with pytest.raises(CleanError):
        check_equivalent_svg(orig, orig, drop_title_desc=True)
    with pytest.raises(CleanError):  # dropped without the flag is a rendered-content difference
        check_equivalent_svg(orig, out)


# ---------------------------------------------------------------- review fixes

def _timed(data):
    t = time.perf_counter()
    result = sniff(data)
    return result, time.perf_counter() - t


@pytest.mark.parametrize("data", [
    b"<?xml ?>" * 250 + b"x", b"<!---->" * 290 + b"x", b"<!--" + b"a" * 8000, b" " * 8000,
    b"<!DOCTYPE svg [" + b"x" * 8000, b"<?xml " + b"?" * 8000,
])
def test_sniff_worst_cases_are_fast(data):
    result, elapsed = _timed(data)
    assert result is False and elapsed < 0.05


def test_sniff_same_answer_on_normal_files():
    assert sniff(b"<?xml version='1.0'?>\n<!-- a - b -->\n<!DOCTYPE svg PUBLIC 'x' 'y'>\n<svg:svg xmlns:svg='u'/>")
    assert sniff(b"<?xml ?><!-- c --><?xml ?><svg/>")
    assert not sniff(b"<?xml ?><!-- c --><html/>")


def test_css_comments_removed_in_style_element_cdata_and_attribute():
    body = ('<style>/* Generator: Illustrator by jdoe */ .a{fill:red}</style>'
            '<style><![CDATA[.b{fill:blue} /* user: jdoe */]]></style>'
            '<rect style="fill:red /* jdoe */;stroke:blue" width="1" height="1"/>')
    out = _clean(_svg(body))
    assert "jdoe" not in _text(out) and "/*" not in _text(out)
    assert ".a{fill:red}" in _text(out) and "CSS comments" in out.removed
    good = out.data
    with pytest.raises(CleanError):  # a comment left in the output
        check_equivalent_svg(_svg(body), good.replace(b".a{fill:red}", b".a{fill:red} /* x */"))
    with pytest.raises(CleanError):  # a rule lost
        check_equivalent_svg(_svg(body), good.replace(b"fill:blue", b"fill:green"))
    assert '"/*"' not in _text(_clean(_svg('<style>.a:before{content:"/* keep */"}</style>')))  # inside a string: kept
    assert "/* keep */" in _text(_clean(_svg('<style>.a:before{content:"/* keep */"}</style>')))


def test_data_in_a_css_string_is_not_a_reference():
    out = _clean(_svg('<style>.a:before{content:"data:x"}</style><text style="font-family:\'data:y\'">t</text>'))
    assert "data:x" in _text(out) and out.lossless


def test_quoted_data_url_is_taken_whole():
    inner = _svg(BODY, INK, 'inkscape:version="1"').decode()
    out = _clean(_svg("<style><![CDATA[.a{background:url('data:image/svg+xml;utf8,%s')}]]></style>" % inner))
    assert "base64," in _text(out) and b"inkscape" not in b"".join(_payloads(out.data))


def test_omit_takes_the_whole_url_argument():
    data = _svg("<style>.a{background:url('data:text/plain,abc) SECRET-TAIL')}</style>")
    out = _clean(data, unknown_members="omit")
    assert "SECRET-TAIL" not in _text(out) and "url(" in _text(out)
    with pytest.raises(Unsupported):  # the data: token must cover the whole argument
        clean_svg(_svg("<style>.a{background:url(x.png data:text/plain,abc)}</style>"))
    with pytest.raises(Unsupported):
        clean_svg(_svg("<style>.a{background:url('https://example.invalid/a.png')}</style>"))


@pytest.mark.parametrize("body", [
    "<style>.a{background:\\75rl(https://tracker.example/p.png)}</style>",
    '<rect style="fill:\\75 rl(http://e.invalid/x)"/>',
    '<set attributeName="href" to="https://tracker.example/x"/>',
    '<set attributeName="xlink:href" to="http://e.invalid/x"/>',
    '<animate attributeName="href" values="#a;http://e.invalid/x" dur="1s"/>',
    "<style>.a{background:image-set('https://e.invalid/a.png' 1x)}</style>",
    "<style>.a{background:-webkit-image-set(url(#a) 1x)}</style>",
    "<style>@font-face{src:src('https://e.invalid/f.woff')}</style>",
    '<rect fill="url(\'http://e.invalid/x\')"/>',
])
def test_more_external_references_refused(body):
    with pytest.raises(Unsupported):
        clean_svg(_svg(body))


def test_internal_animation_of_href_is_allowed():
    assert _clean(_svg('<set attributeName="href" to="#a"/><set attributeName="fill" to="red"/>')).lossless


def test_one_budget_per_document(monkeypatch):
    pytest.importorskip("PIL")
    raw = _png_exif()
    monkeypatch.setattr(svg.zc, "MAX_TOTAL", int(len(raw) * 1.5))
    _clean(_svg('<image href="%s"/>' % _uri(raw)))
    with pytest.raises(CleanError):
        clean_svg(_svg('<image href="%s"/><image href="%s"/>' % (_uri(raw), _uri(raw))))


def test_all_data_attributes_removed_and_data_head_normalised():
    pytest.importorskip("PIL")
    data = _svg('<g data-original-file="C:\\\\Users\\\\jdoe\\\\logo.ai" data-x="1"><image href="%s"/></g>'
                % _uri(_png_exif(), "image/png;name=jdoe-passport.png"))
    out = _clean(data)
    text = _text(out)
    assert "data-" not in text and "jdoe" not in text and "name=" not in text
    assert 'href="data:image/png;base64,' in text and "custom data-* attributes" in out.removed


def test_exported_strip_css_comments():
    assert svg.strip_css_comments("a/* x */b") == ("a b", True)
    assert svg.strip_css_comments('content:"/*"') == ('content:"/*"', False)


def test_exported_clean_data_uris_for_css_and_attribute_values():
    pytest.importorskip("PIL")
    raw = _png_exif()
    budget = svg.zc.Budget()
    css = "a{background:url(%s)} b{content:'data:x'}" % _uri(raw)
    cleaned, notes = svg.clean_data_uris(css, budget=budget)
    assert b"SecretMaker" not in b"".join(_payloads(cleaned.encode())) and "content:'data:x'" in cleaned
    assert "embedded image metadata" in notes.removed
    svg.check_data_uris(css, cleaned)
    as_bytes, _n = svg.clean_data_uris(css.encode("utf-8"), budget=budget)
    assert isinstance(as_bytes, bytes)
    uri, _n = svg.clean_data_uris(_uri(raw), budget=budget, whole=True)
    assert uri.startswith("data:image/png;base64,") and b"SecretMaker" not in base64.b64decode(uri.split(",")[1])
    svg.check_data_uris(_uri(raw), uri, whole=True)
    with pytest.raises(CleanError):
        svg.check_data_uris(css, css)  # metadata still inside the payload
    with pytest.raises(Unsupported):
        svg.clean_data_uris("a{background:url(http://e.invalid/x)}", budget=budget)
    odd = _uri(b"not an image", "application/octet-stream")
    with pytest.raises(Unsupported):
        svg.clean_data_uris(odd, budget=budget, whole=True)
    omitted, notes = svg.clean_data_uris(odd, budget=budget, whole=True, unknown_members="omit")
    assert omitted is None and notes.content_changed
    svg.check_data_uris(odd, None, whole=True, unknown_members="omit")
    kept, notes = svg.clean_data_uris(odd, budget=budget, whole=True, unknown_members="keep")
    assert notes.kept_unclean
