"""Hidden text inside deeply nested Form XObjects is removed, or the file is refused; never left silently."""
import io

import pikepdf
import pytest
from pikepdf import Array, Dictionary, Name

from shiva.metadata import CleanError
from shiva.metadata.pdf import clean_pdf, scan_pdf

_SECRET = b"DEEPHIDDEN"


def _form(pdf, content, resources):
    f = pdf.make_stream(content)
    f.Type = Name.XObject
    f.Subtype = Name.Form
    f.BBox = Array([0, 0, 600, 800])
    f.Resources = resources
    return f


def _nested(depth, cycle=False):
    pdf = pikepdf.new()
    font = pdf.make_indirect(Dictionary(Type=Name.Font, Subtype=Name.Type1, BaseFont=Name.Helvetica))
    fonts = Dictionary(F1=font)
    cur = _form(pdf, b"q 3 Tr BT /F1 12 Tf (" + _SECRET + b") Tj ET Q", Dictionary(Font=fonts))
    innermost = cur
    for _ in range(depth):
        cur = _form(pdf, b"/X Do", Dictionary(XObject=Dictionary(X=cur), Font=fonts))
    if cycle:
        innermost.Resources = Dictionary(XObject=Dictionary(X=cur), Font=fonts)
    page = pdf.add_blank_page(page_size=(612, 792))
    page.Resources = Dictionary(XObject=Dictionary(X=cur), Font=fonts)
    page.Contents = pdf.make_stream(b"/X Do")
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


def _has_secret(data):
    with pikepdf.open(io.BytesIO(data)) as p:
        return any(_SECRET in o.read_bytes() for o in p.objects if isinstance(o, pikepdf.Stream))


@pytest.mark.parametrize("depth", [3, 8, 9, 40, 63, 64])
def test_hidden_text_removed_at_any_supported_depth(depth):
    src = _nested(depth)
    assert "hidden_text" in {c.key for c in scan_pdf(src)}
    assert not _has_secret(clean_pdf(src, {"hidden_text"}).data)


@pytest.mark.parametrize("depth", [65, 70, 200])
def test_too_deep_is_refused_not_ignored(depth):
    src = _nested(depth)
    with pytest.raises(CleanError, match="nested too deeply"):
        scan_pdf(src)
    with pytest.raises(CleanError, match="nested too deeply"):
        clean_pdf(src, {"hidden_text"})


def test_form_cycle_still_terminates():
    src = _nested(3, cycle=True)
    assert not _has_secret(clean_pdf(src, {"hidden_text"}).data)
