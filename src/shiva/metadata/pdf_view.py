"""Picture of one PDF page as plain pixels, so that the window never has to open or decode a file it was given.

The page is drawn in the same way as in pdf_hidden (comments and form fields included), so that the places of its findings,
which are fractions of the page, fit this picture."""
from __future__ import annotations

from . import CleanError
from .pdf_hidden import _File, _flat_page
from .worker import MAX_PICTURE, MAX_SIDE

SCALE = 2.0                   # 144 dots per inch


def draw_page(data: bytes, number: object) -> tuple[int, int, bytes]:
    """(width, height, three bytes per pixel in the order red, green, blue) of page `number`, counted from 1."""
    from .pdf_flatten import _pdfium
    pdfium = _pdfium()
    try:
        doc = pdfium.PdfDocument(data)
        try:
            if type(number) is not int or not 1 <= number <= len(doc):
                raise CleanError("The PDF has no such page")
            page = _flat_page(pdfium.raw, doc, number - 1, _File())
            w, h = page.get_size()
            # sizes are rounded up to whole pixels: leave room for one more row and column
            scale = min(SCALE, ((MAX_PICTURE - 2 * MAX_SIDE) / max(w * h, 1.0)) ** 0.5, (MAX_SIDE - 1) / max(w, h, 1.0))
            img = page.render(scale=scale, may_draw_forms=False).to_pil().convert("RGB")
        finally:
            doc.close()
    except pdfium.PdfiumError as e:
        raise CleanError("The page could not be drawn; the PDF may be damaged or protected by a password") from e
    return *img.size, img.tobytes()
