"""TIFF metadata cleaner: every page is rebuilt from its decoded pixels, so no tag of the original is copied.

Pillow changes some pixel forms while decoding (16-bit colour becomes 8-bit, an unnamed extra channel is dropped, ...),
and comparing decoded pixels cannot see that. The input's own directory entries are therefore read first and only
forms that survive decoding are accepted; everything else is refused. The output is checked against the same entries.
"""
from __future__ import annotations

import io
import struct
import warnings

from . import CleanError, CleanOutcome, Unsupported
from .jpeg import ROTATED

_MAGIC = (b"II*\0", b"MM\0*")
_BIG_MAGIC = (b"II+\0", b"MM\0+")
_MAX_PIXELS = 100_000_000     # all pages together
_MAX_PAGES = 500
_MAX_ENTRIES = 1000

_NEW_SUBFILE, _OLD_SUBFILE, _WIDTH, _HEIGHT, _BITS, _COMPRESSION, _PHOTO = 254, 255, 256, 257, 258, 259, 262
_STRIP_OFFSETS, _ORIENTATION, _SPP, _ROWS, _STRIP_COUNTS, _PLANAR = 273, 274, 277, 278, 279, 284
_PREDICTOR, _COLORMAP, _TILE_WIDTH, _SUBIFDS, _EXTRA, _SAMPLE_FORMAT = 317, 320, 322, 330, 338, 339
_XMP, _IPTC, _PHOTOSHOP, _EXIF, _ICC, _GPS, _MAKERNOTE, _DNG = 700, 33723, 34377, 34665, 34675, 34853, 37500, 50706
_INK_SET, _LAYERS = 332, 37724     # 37724: where Photoshop keeps the layers of a layered TIFF

# what a rebuilt page may carry (the ICC profile only when it is kept)
_OUTPUT_TAGS = frozenset((_WIDTH, _HEIGHT, _BITS, _COMPRESSION, _PHOTO, _STRIP_OFFSETS, _SPP, _ROWS, _STRIP_COUNTS,
                          _PLANAR, _COLORMAP, _EXTRA, _SAMPLE_FORMAT))
# tags that only say how the data is stored (347: JPEG tables; 529-532: YCbCr coding), not reported as removed
_STRUCTURE = _OUTPUT_TAGS | {_NEW_SUBFILE, _OLD_SUBFILE, _PREDICTOR, 266, 347, 529, 530, 531, 532}
_CATEGORY = {
    _EXIF: "Exif", _GPS: "Exif GPS", _XMP: "XMP", _IPTC: "IPTC/Photoshop", _PHOTOSHOP: "IPTC/Photoshop",
    _ICC: "colour profile (ICC)", 282: "print resolution", 283: "print resolution", 296: "print resolution",
    _ORIENTATION: "orientation tag (applied to the image)",
}
_CATEGORY.update(dict.fromkeys((269, 270, 271, 272, 285, 305, 306, 315, 316, 33432),
                               "TIFF description, author, camera, software and date tags"))
_CATEGORY.update(dict.fromkeys((33550, 33922, 34264, 34735, 34736, 34737), "map georeferencing"))
_LOSSLESS = (1, 5, 8, 32946, 32773)     # none, LZW, Deflate (two ids), PackBits
_FAX = (2, 3, 4)                        # bilevel only
_JPEG = 7
_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4}
_FORMATS = {1: "B", 3: "H", 4: "I", 13: "I"}


def sniff(data: bytes) -> bool:
    return data[:4] in _MAGIC or data[:4] in _BIG_MAGIC


def _read_ifd(data: bytes, order: str, at: int) -> tuple[dict, int]:
    """One directory: {tag: integer values, or () for a type that holds no plain integers}, and the next offset."""
    if at < 8 or at + 2 > len(data):
        raise CleanError("Malformed TIFF (directory outside the file)")
    count = struct.unpack_from(order + "H", data, at)[0]
    end = at + 2 + 12 * count
    if not count or count > _MAX_ENTRIES or end + 4 > len(data):
        raise CleanError("Malformed TIFF (directory size)")
    tags: dict = {}
    for k in range(count):
        tag, kind, n = struct.unpack_from(order + "HHI", data, at + 2 + 12 * k)
        if tag in tags:
            raise CleanError("Malformed TIFF (duplicate tag)")
        size = _SIZES.get(kind, 0) * n
        where = at + 2 + 12 * k + 8
        if size > 4:
            where = struct.unpack_from(order + "I", data, where)[0]
            if where + size > len(data):
                raise CleanError("Malformed TIFF (value outside the file)")
        tags[tag] = struct.unpack_from(order + "%d%s" % (n, _FORMATS[kind]), data, where) if kind in _FORMATS and size else ()
    return tags, struct.unpack_from(order + "I", data, end)[0]


def _walk(data: bytes) -> tuple[str, list[dict]]:
    if data[:4] in _BIG_MAGIC:
        raise Unsupported("BigTIFF is not supported")
    if data[:4] not in _MAGIC or len(data) < 8:
        raise CleanError("Not a TIFF file (bad signature)")
    order = "<" if data[:2] == b"II" else ">"
    at = struct.unpack_from(order + "I", data, 4)[0]
    pages: list[dict] = []
    seen: set[int] = set()
    while at:
        if at in seen:
            raise CleanError("Malformed TIFF (directory loop)")
        if len(pages) >= _MAX_PAGES:
            raise CleanError("TIFF has too many pages")
        seen.add(at)
        tags, at = _read_ifd(data, order, at)
        pages.append(tags)
    if not pages:
        raise CleanError("TIFF has no image data")
    return order, pages


def _one(tags: dict, tag: int, default: int | None = None) -> int:
    v = tags.get(tag)
    if v:
        return v[0]
    if tag in tags or default is None:
        raise CleanError("Malformed TIFF (missing or unreadable tag %d)" % tag)
    return default


def _refuse_raw(data: bytes, order: str, pages: list[dict]) -> None:
    """Camera RAW files are TIFF containers whose first picture is often only a preview."""
    raw = data[8:10] == b"CR"
    maker = False
    for tags in pages:
        raw = raw or _DNG in tags or _SUBIFDS in tags or _one(tags, _PHOTO, 0) in (32803, 34892)
        if _EXIF in tags:
            exif, _next = _read_ifd(data, order, _one(tags, _EXIF))
            maker = maker or _MAKERNOTE in exif
    if raw:
        raise Unsupported("Camera RAW files (and TIFF files laid out like them) are not supported")
    if maker:
        raise Unsupported("This TIFF carries camera maker data, like a camera RAW file")


def _is_preview(tags: dict) -> bool:
    return bool(_one(tags, _NEW_SUBFILE, 0) & 1) or _one(tags, _OLD_SUBFILE, 1) == 2


def _form(tags: dict) -> tuple[str, int, int]:
    """The pixel form of one page as it will be written: (Pillow mode, bits per sample, photometric).
    Raises Unsupported for any form that decoding would change."""
    spp = _one(tags, _SPP, 1)
    bits = tags.get(_BITS, (1,))
    extra = tags.get(_EXTRA, ())
    photo = _one(tags, _PHOTO)
    comp = _one(tags, _COMPRESSION, 1)
    refused = Unsupported("This TIFF pixel format or layout is not supported: cleaning it could change the image")
    if (len(bits) != spp or len(set(bits)) != 1 or set(tags.get(_SAMPLE_FORMAT, (1,))) != {1}
            or _TILE_WIDTH in tags or (spp > 1 and _one(tags, _PLANAR, 1) != 1)):
        raise refused
    b = bits[0]
    if comp not in _LOSSLESS and not (comp in _FAX and b == 1) and not (comp == _JPEG and b == 8 and photo in (1, 2, 6)):
        raise Unsupported("This TIFF compression is not supported")
    if _one(tags, _PREDICTOR, 1) != 1 and comp not in (5, 8, 32946):
        raise refused
    if photo == 3 and len(tags.get(_COLORMAP, ())) != 3 * 2 ** b:
        raise CleanError("Malformed TIFF (palette size)")
    if photo == 5 and _one(tags, _INK_SET, 1) != 1:
        raise refused                                   # four inks that are not cyan, magenta, yellow and black
    if spp == 1 and not extra:
        if photo in (0, 1) and b == 1:
            return "1", 1, 1
        if photo in (0, 1) and b in (4, 8):
            return "L", 8, 1
        if photo == 1 and b == 16:
            return "I;16", 16, 1
        if photo == 3 and b in (1, 2, 4, 8):
            return "P", 8, 3
    elif b == 8:
        if photo == 1 and spp == 2 and extra == (2,):
            return "LA", 8, 1
        if photo == 2 and spp == 3 and not extra:
            return "RGB", 8, 2
        if photo == 2 and spp == 4 and extra == (2,):
            return "RGBA", 8, 2
        if photo == 5 and spp == 4 and not extra:
            return "CMYK", 8, 5
        if photo == 6 and spp == 3 and not extra and comp == _JPEG:
            return "RGB", 8, 2
    raise refused


def _check_strips(data: bytes, tags: dict, form_bits: int) -> None:
    """Every strip must be inside the file, and an uncompressed one must hold all of its rows: Pillow otherwise reads
    on into whatever follows (tag values, for example) and shows those bytes as pixels."""
    w, h, spp = _one(tags, _WIDTH), _one(tags, _HEIGHT), _one(tags, _SPP, 1)
    rows = min(_one(tags, _ROWS, h), h)
    offsets, counts = tags.get(_STRIP_OFFSETS, ()), tags.get(_STRIP_COUNTS, ())
    if not rows or len(offsets) != len(counts) or len(offsets) != (h + rows - 1) // rows:
        raise CleanError("Malformed TIFF (image data layout)")
    raw = _one(tags, _COMPRESSION, 1) == 1
    for i, (at, count) in enumerate(zip(offsets, counts)):
        need = min(rows, h - i * rows) * ((w * spp * form_bits + 7) // 8) if raw else 1
        if count < need or at + count > len(data):
            raise CleanError("Truncated TIFF image data")


def _plan(data: bytes) -> tuple[list[int], list[dict]]:
    """(indexes of the pages to rebuild, all pages)."""
    order, pages = _walk(data)
    if any(_LAYERS in tags for tags in pages):
        raise Unsupported("TIFF files with Photoshop layers are not supported: the layers would be lost")
    _refuse_raw(data, order, pages)
    if _is_preview(pages[0]):
        raise Unsupported("The first page of this TIFF is only a preview")
    keep, total = [], 0
    size = (_one(pages[0], _WIDTH), _one(pages[0], _HEIGHT))
    for i, tags in enumerate(pages):
        w, h = _one(tags, _WIDTH), _one(tags, _HEIGHT)
        if _one(tags, _NEW_SUBFILE, 0) & 4:
            raise Unsupported("TIFF transparency mask pages are not supported")
        if i and _is_preview(tags):
            if not (w < size[0] and h < size[1]):
                raise Unsupported("A TIFF page marked as a preview is not smaller than the first page")
            continue
        total += w * h
        if not w or not h:
            raise CleanError("Malformed TIFF (image size)")
        if total > _MAX_PIXELS:
            raise CleanError("TIFF has too many pixels")
        _form(tags)                                        # refuses before anything is decoded
        _check_strips(data, tags, tags.get(_BITS, (1,))[0])
        keep.append(i)
    return keep, pages


def _clear_hidden_colour(mode: str, size: tuple[int, int], raw: bytes) -> bytes:
    """Colour under fully transparent pixels cannot be seen but can carry data; make it black."""
    if mode not in ("LA", "RGBA"):
        return raw
    from PIL import Image
    img = Image.frombytes(mode, size, raw)
    shown = img.getchannel("A").point(lambda v: 255 if v else 0)
    return Image.composite(img, Image.new(mode, size), shown).tobytes()


def _decode(data: bytes, indexes: list[int], count: int) -> list[tuple[str, tuple[int, int], bytes, list | None, bytes | None]]:
    """[(mode, size, pixels with 16-bit samples little-endian, palette, ICC profile)] of the given pages."""
    from PIL import Image
    old = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = _MAX_PIXELS
    pages = []
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data), formats=["TIFF"]) as im:
                if getattr(im, "n_frames", 1) != count:
                    raise CleanError("TIFF page count is inconsistent")
                for i in indexes:
                    im.seek(i)
                    icc = im.tag_v2.get(_ICC)                # per page; im.info keeps an earlier page's profile
                    if _ORIENTATION not in im.tag_v2 and im.getexif().get(_ORIENTATION, 1) != 1:
                        raise Unsupported("This TIFF's rotation is given only in XMP data, which is not supported")
                    im.load()
                    mode, raw = im.mode, im.tobytes()
                    if mode == "I;16B":
                        swapped = bytearray(raw)
                        swapped[0::2], swapped[1::2] = raw[1::2], raw[0::2]
                        mode, raw = "I;16", bytes(swapped)
                    pages.append((mode, im.size, raw, im.getpalette() if mode == "P" else None, icc))
    except (CleanError, Unsupported):
        raise
    except Exception as exc:
        raise CleanError("TIFF could not be decoded: %s" % exc) from exc
    finally:
        Image.MAX_IMAGE_PIXELS = old
    return pages


def _note(lst: list[str], item: str) -> None:
    if item not in lst:
        lst.append(item)


def _require_profile(tags: dict, icc: bytes | None) -> None:
    """Pillow skips a large tag value, with only a warning, when pages share it. Never call such a profile kept."""
    if _ICC in tags and not icc:
        raise Unsupported("A colour profile in this TIFF cannot be read, so it cannot be kept")


def clean_tiff(data: bytes, *, keep_icc: bool = False) -> CleanOutcome:
    data = bytes(data)
    keep, pages = _plan(data)
    out = CleanOutcome(data=b"")
    if any(_one(pages[i], _ORIENTATION, 1) != 1 for i in keep):
        out.content_changed.append(ROTATED)      # many TIFF viewers ignore the tag, so the copy can look turned
    for tags in pages:
        for tag in sorted(tags):
            if tag == _ICC and keep_icc:
                _note(out.kept, "colour profile (ICC)")
            elif tag == _ORIENTATION and tags[tag] == (1,):
                continue
            elif tag not in _STRUCTURE:
                _note(out.removed, _CATEGORY.get(tag, "other TIFF tags"))
    if len(keep) < len(pages):
        _note(out.removed, "TIFF preview pages")
    forms = [_form(pages[i]) for i in keep]
    from PIL import Image
    images = []
    for i, (mode, _bits, _photo), (got, size, raw, palette, icc) in zip(keep, forms, _decode(data, keep, len(pages))):
        if keep_icc:
            _require_profile(pages[i], icc)
        if got != mode:
            raise Unsupported("This TIFF pixel format or layout is not supported: cleaning it could change the image")
        img = Image.frombytes(mode, size, _clear_hidden_colour(mode, size, raw))
        if palette is not None:
            img.putpalette(palette)
        if keep_icc and icc:
            img.info["icc_profile"] = icc
        images.append(img)
    buf = io.BytesIO()
    first, rest = images[0], images[1:]
    more = {"save_all": True, "append_images": rest} if rest else {}
    first.save(buf, "TIFF", compression="tiff_adobe_deflate", **more)
    out.data = buf.getvalue()
    return out


def check_equivalent_tiff(original: bytes, cleaned: bytes, *, keep_icc: bool = False) -> None:
    original, cleaned = bytes(original), bytes(cleaned)
    keep, before = _plan(original)
    _order, after = _walk(cleaned)
    if len(after) != len(keep):
        raise CleanError("Cleaned TIFF has a different number of pages")
    allowed = _OUTPUT_TAGS | ({_ICC} if keep_icc else set())
    for i, tags in zip(keep, after):
        extra = sorted(set(tags) - allowed)
        if extra:
            raise CleanError("Cleaned TIFF still has a tag that should be gone (%d)" % extra[0])
        source = before[i]
        mode, bits, photo = _form(source)
        spp = _one(source, _SPP, 1)
        if (set(tags.get(_BITS, (1,))) != {bits} or _one(tags, _SPP, 1) != spp or _one(tags, _PHOTO) != photo
                or set(tags.get(_SAMPLE_FORMAT, (1,))) != {1}):
            raise CleanError("Cleaned TIFF has a different pixel format")
        w, h = _one(source, _WIDTH), _one(source, _HEIGHT)
        if _one(source, _ORIENTATION, 1) in (5, 6, 7, 8):
            w, h = h, w
        if (_one(tags, _WIDTH), _one(tags, _HEIGHT)) != (w, h):
            raise CleanError("Cleaned TIFF has a different image size")
    a = _decode(original, keep, len(before))
    b = _decode(cleaned, list(range(len(after))), len(after))
    for i, pa, pb in zip(keep, a, b):
        if keep_icc:
            _require_profile(before[i], pa[4])
        palette = None if pa[3] is None else pa[3] + [0] * (768 - len(pa[3]))    # written back with 256 entries
        if pa[:2] != pb[:2] or _clear_hidden_colour(*pa[:3]) != pb[2] or palette != pb[3]:
            raise CleanError("Cleaned TIFF pixels differ from the original")
        if keep_icc and pa[4] != pb[4]:
            raise CleanError("Cleaned TIFF lost its colour profile")
