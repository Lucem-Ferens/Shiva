"""One page of a PDF as pixels, drawn in the helper; the window checks the answer and decodes nothing."""
import io

import pikepdf
import pytest
from PIL import Image

from shiva.metadata import CleanError, pdf_view, runner, worker
from shiva.metadata.pdf_hidden import inspect_pdf
from test_metadata_pdf_hidden import VISIBLE, make, show


def blank(width, height, **keys):
    with pikepdf.new() as pdf:
        pdf.add_blank_page(page_size=(100, 100))
        page = pdf.pages[0].obj
        page.MediaBox = pikepdf.Array([0, 0, width, height])
        for k, v in keys.items():
            page["/" + k] = v
        buf = io.BytesIO()
        pdf.save(buf)
        return buf.getvalue()


def test_page_comes_back_as_pixels():
    w, h, raw = runner.page_picture(make(VISIBLE), 1)
    assert (w, h) == (800, 600) and len(raw) == w * h * 3
    assert Image.frombytes("RGB", (w, h), raw).convert("L").getextrema()[0] < 60


def test_the_place_of_a_finding_fits_the_picture():
    data = make(VISIBLE + "0 g 40 90 300 40 re f " + show(before="0 g", at="50 105 Td"))
    left, top, right, bottom = inspect_pdf(data)["found"][0]["boxes"][0]
    w, h, raw = runner.page_picture(data, 1)
    part = Image.frombytes("RGB", (w, h), raw).crop((round(left * w), round(top * h), round(right * w), round(bottom * h)))
    assert part.convert("L").getextrema()[1] < 20                      # all black there: the bar that covers the text


def test_comments_are_drawn():
    with pikepdf.open(io.BytesIO(make(VISIBLE))) as pdf:
        look = pdf.make_stream(b"1 0 0 rg 0 0 50 50 re f", Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Form, BBox=[0, 0, 50, 50])
        pdf.pages[0].obj.Annots = pdf.make_indirect(pikepdf.Array([pdf.make_indirect(pikepdf.Dictionary(
            Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Stamp, Rect=[300, 20, 350, 70], F=4, AP=pikepdf.Dictionary(N=look)))]))
        buf = io.BytesIO()
        pdf.save(buf)
    w, h, raw = runner.page_picture(buf.getvalue(), 1)
    assert Image.frombytes("RGB", (w, h), raw).getpixel((650, 510)) == (255, 0, 0)


@pytest.mark.parametrize("width, height, keys", [(14400, 14400, {}), (14400, 3, {}), (3, 14400, {}), (612, 792, {"Rotate": 90}),
                                                 (0.5, 0.5, {}), (200000, 200000, {})])
def test_any_page_size_stays_within_the_limit(width, height, keys):
    try:
        w, h, raw = runner.page_picture(blank(width, height, **keys), 1)
    except CleanError:
        return                                                          # a page that cannot be drawn is an error, not a wrong picture
    assert w * h <= worker.MAX_PICTURE and len(raw) == w * h * 3
    if keys:
        assert w > h


@pytest.mark.parametrize("number", [0, -1, 2, "1", True, None, 1.0])
def test_wrong_page_number_is_an_error(number):
    with pytest.raises(CleanError, match="no such page"):
        pdf_view.draw_page(make(VISIBLE), number)


def test_damaged_and_other_files():
    with pytest.raises(CleanError):
        runner.page_picture(b"%PDF-1.4 nothing", 1)
    answer, _ = worker.parse_frame(worker.handle(worker._frame({"op": "page", "format": "png", "page": 1}, b"x")))
    assert answer["ok"] is False and answer["kind"] == "unsupported"


@pytest.mark.parametrize("size, payload", [
    ([2, 2], b"x" * 11), ([2, 2], b"x" * 13), ([2, 2], b""), (None, b"x" * 12), ([2], b"x" * 6), ([2.0, 2], b"x" * 12), ([True, 4], b"x" * 12),
    ([0, 0], b""), ([-2, -2], b"x" * 12), ([4001, 1000], b"x" * 12_003_000), ([10_001, 1], b"x" * 30_003), ("22", b"x" * 12),
])
def test_an_answer_with_another_size_is_refused(monkeypatch, size, payload):
    monkeypatch.setattr(runner, "_call_worker", lambda *a, **k: (worker.sanitize_response({"ok": True, "size": size}), payload))
    with pytest.raises(CleanError, match="not complete"):
        runner.page_picture(b"%PDF-", 1)


def test_the_answer_has_its_own_small_limit(monkeypatch):
    seen = {}
    monkeypatch.setattr(runner, "_call_worker", lambda *a, **k: seen.update(k) or (worker.sanitize_response({"ok": True, "size": [1, 1]}), b"xyz"))
    assert runner.page_picture(b"%PDF-", 1) == (1, 1, b"xyz")
    assert 3 * worker.MAX_PICTURE < seen["cap"] < 20_000_000
