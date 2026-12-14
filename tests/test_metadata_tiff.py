import io
import struct

import pytest

from shiva import agecli, steps
from shiva.metadata import CleanError, Unsupported, dispatch, tiff

Image = pytest.importorskip("PIL.Image")


def build(pages, order="<", magic=42, head=b""):
    """Hand-made TIFF. Each page: {"tags": {tag: (type, values)}, "data": strip bytes, "rows": strips or None}.
    A value given as bytes is written as type 7 (undefined) or 2 (text)."""
    fmt = {1: "B", 3: "H", 4: "I"}
    body = bytearray((b"II" if order == "<" else b"MM") + struct.pack(order + "HI", magic, 0) + head)
    link = 4
    for page in pages:
        tags = dict(page["tags"])
        strips = page["data"] if isinstance(page["data"], list) else [page["data"]]
        offsets = []
        for s in strips:
            offsets.append(len(body))
            body += s + b"\0" * (len(s) & 1)
        tags.setdefault(273, (4, offsets))
        tags.setdefault(279, (4, [len(s) for s in strips]))
        entries = b""
        for tag in sorted(tags):
            kind, values = tags[tag]
            raw = values if isinstance(values, bytes) else struct.pack(order + fmt[kind] * len(values), *values)
            if len(raw) <= 4:
                value = raw.ljust(4, b"\0")
            else:
                value = struct.pack(order + "I", len(body))
                body += raw + b"\0" * (len(raw) & 1)
            entries += struct.pack(order + "HHI", tag, kind, len(values)) + value
        at = len(body)
        body[link:link + 4] = struct.pack(order + "I", at)
        body += struct.pack(order + "H", len(tags)) + entries
        link = len(body)
        body += b"\0\0\0\0"
    return bytes(body)


def page(w, h, bits, photo, data, **extra):
    tags = {256: (3, [w]), 257: (3, [h]), 258: (3, bits), 259: (3, [1]), 262: (3, [photo]), 277: (3, [len(bits)]),
            278: (3, [h])}
    tags.update({int(k[1:]): v for k, v in extra.items()})
    return {"tags": tags, "data": data}


def clean(data, **options):
    return dispatch.clean_and_check("tiff", data, options)


def pixels(data, index=0):
    with Image.open(io.BytesIO(data)) as im:
        im.seek(index)
        im.load()
        return im.mode, im.size, im.tobytes()


def test_detected_by_content():
    for order in "<>":
        assert dispatch.detect(build([page(2, 1, [8], 1, b"ab")], order)) == "tiff"


def test_every_metadata_location_is_removed():
    canary = b"CANARY-TIFF\0"
    text = (2, canary)
    extra = {"t%d" % tag: text for tag in (269, 270, 271, 272, 285, 305, 306, 315, 316, 33432)}
    extra.update(t700=(1, list(canary)), t33723=(1, list(canary)), t34377=(1, list(canary)), t65000=text,
                 t34675=(1, list(canary)), t282=(4, [300]))
    first = page(2, 1, [8], 1, b"ab", **extra)
    data = build([first])
    # Exif and GPS directories, appended and pointed to
    for pointer in (34665, 34853):
        at = len(data)
        sub = struct.pack("<HHHII", 1, 37510, 2, len(canary), at + 18) + b"\0\0\0\0" + canary
        data = build([page(2, 1, [8], 1, b"ab", **extra, **{"t%d" % pointer: (4, [0])})])
        at = len(data)
        sub = struct.pack("<HHHII", 1, 37510, 2, len(canary), at + 18) + b"\0\0\0\0" + canary
        data = build([page(2, 1, [8], 1, b"ab", **extra, **{"t%d" % pointer: (4, [at])})]) + sub
        out = clean(data)
        assert b"CANARY" not in out.data
        assert pixels(out.data) == pixels(data)
        assert {"XMP", "IPTC/Photoshop", "TIFF description, author, camera, software and date tags", "other TIFF tags",
                "print resolution", "colour profile (ICC)"} <= set(out.removed)
        assert ("Exif" if pointer == 34665 else "Exif GPS") in out.removed


def test_colour_profile_is_kept_only_on_request():
    data = build([page(1, 1, [8, 8, 8], 2, b"abc", t34675=(1, list(b"PROFILE-BYTES")))])
    assert b"PROFILE-BYTES" not in clean(data).data
    out = clean(data, keep_icc=True)
    assert b"PROFILE-BYTES" in out.data and "colour profile (ICC)" in out.kept


ACCEPTED = {
    "bilevel": page(8, 2, [1], 1, b"\x0f\xf0"),
    "bilevel white is zero": page(8, 2, [1], 0, b"\x0f\xf0"),
    "gray 4-bit": page(2, 1, [4], 1, b"\x3c"),
    "gray 8-bit": page(3, 1, [8], 1, b"abc"),
    "gray white is zero": page(2, 1, [8], 0, b"\x00\xc8"),
    "gray 16-bit": page(2, 1, [16], 1, b"\x34\x12\xcd\xab"),
    "gray and alpha": page(1, 1, [8, 8], 1, b"ab", t338=(3, [2])),
    "palette 1-bit": page(8, 1, [1], 3, b"\x5a", t320=(3, [0, 65535] * 3)),
    "palette 4-bit": page(2, 1, [4], 3, b"\x1f", t320=(3, [(i * 1371) % 65536 for i in range(48)])),
    "palette": page(2, 1, [8], 3, b"\x00\x01", t320=(3, [(i * 257) % 65536 for i in range(768)])),
    "RGB": page(2, 1, [8, 8, 8], 2, b"abcdef"),
    "RGBA": page(1, 1, [8, 8, 8, 8], 2, b"abcd", t338=(3, [2])),
    "CMYK": page(1, 1, [8, 8, 8, 8], 5, b"abcd"),
}


@pytest.mark.parametrize("name", ACCEPTED)
@pytest.mark.parametrize("order", ["<", ">"])
def test_accepted_forms_keep_their_pixels(name, order):
    p = ACCEPTED[name]
    if name == "gray 16-bit" and order == ">":
        p = page(2, 1, [16], 1, b"\x12\x34\xab\xcd")
    data = build([p], order)
    out = clean(data)
    want = pixels(data)
    got = pixels(out.data)
    if p["tags"][262][1] == [3]:
        with Image.open(io.BytesIO(data)) as a, Image.open(io.BytesIO(out.data)) as b:
            assert a.convert("RGB").tobytes() == b.convert("RGB").tobytes()
    if want[0] == "I;16B":
        assert got[2] in (want[2], bytes([want[2][1], want[2][0], want[2][3], want[2][2]]))
    else:
        assert got == want


def test_sixteen_bit_gray_values_survive():
    out = clean(build([page(2, 1, [16], 1, b"\x12\x34\xab\xcd")], ">"))
    with Image.open(io.BytesIO(out.data)) as im:
        assert [im.getpixel((0, 0)), im.getpixel((1, 0))] == [0x1234, 0xABCD]


def test_multiple_strips_and_compressed_input():
    p = page(2, 2, [8], 1, [b"ab", b"cd"])
    p["tags"][278] = (3, [1])
    assert pixels(clean(build([p])).data)[2] == b"abcd"
    for comp in ("tiff_lzw", "tiff_adobe_deflate", "packbits", "jpeg"):
        buf = io.BytesIO()
        Image.new("RGB", (16, 16), (10, 200, 30)).save(buf, "TIFF", compression=comp)
        assert pixels(clean(buf.getvalue()).data) == pixels(buf.getvalue()), comp


@pytest.mark.parametrize("orientation", range(1, 9))
def test_orientation_is_applied_to_the_picture(orientation):
    from PIL import ImageOps
    data = build([page(3, 2, [8], 1, bytes(range(6)), t274=(3, [orientation]))])
    plain = Image.frombytes("L", (3, 2), bytes(range(6)))
    exif = plain.getexif()
    exif[274] = orientation
    want = ImageOps.exif_transpose(plain)
    out = clean(data)
    assert pixels(out.data) == ("L", want.size, want.tobytes())
    assert ("orientation tag (applied to the image)" in out.removed) == (orientation != 1)
    assert bool(out.content_changed) == (orientation != 1)


@pytest.mark.skipif(not (agecli.bin_dir() / "age.exe").is_file(), reason="run tools/fetch_third_party.py or set SHIVA_AGE_DIR")
@pytest.mark.parametrize("orientation,kept", [(1, False), (3, True)])
def test_a_turned_original_is_not_shredded_without_confirmation(tmp_path, orientation, kept):
    src = tmp_path / "scan.tif"
    src.write_bytes(build([page(3, 2, [8], 1, bytes(range(6)), t274=(3, [orientation]))]))
    result = steps.run_steps([src], "correct horse battery staple", steps.StepOptions(clean=True, encrypt=True, shred=True))[0]
    assert result.ok and src.exists() == kept


def test_all_pages_are_kept_and_a_preview_is_dropped():
    big = page(4, 4, [8], 1, b"A" * 16)
    second = page(2, 2, [8, 8, 8], 2, b"B" * 12, t270=(2, b"CANARY\0"))
    thumb = page(2, 2, [8], 1, b"THMB", t254=(4, [1]))
    out = clean(build([big, second, thumb]))
    assert pixels(out.data, 0)[2] == b"A" * 16 and pixels(out.data, 1)[2] == b"B" * 12
    assert len(tiff._walk(out.data)[1]) == 2 and "TIFF preview pages" in out.removed
    assert b"CANARY" not in out.data and b"THMB" not in out.data


REFUSED = {
    "16-bit colour": page(1, 1, [16, 16, 16], 2, b"abcdef"),
    "unnamed extra channel": page(1, 1, [8, 8, 8, 8], 2, b"abcd", t338=(3, [0])),
    "associated alpha": page(1, 1, [8, 8, 8, 8], 2, b"abcd", t338=(3, [1])),
    "two extra channels": page(1, 1, [8] * 5, 2, b"abcde", t338=(3, [2, 0])),
    "signed samples": page(1, 1, [16], 1, b"ab", t339=(3, [2])),
    "float samples": page(1, 1, [32], 1, b"abcd", t339=(3, [3])),
    "planar": page(1, 1, [8, 8, 8], 2, [b"a", b"b", b"c"], t284=(3, [2])),
    "Lab": page(1, 1, [8, 8, 8], 8, b"abc"),
    "tiled": page(1, 1, [8], 1, b"a", t322=(3, [16])),
    "unknown compression": page(1, 1, [8], 1, b"a", t259=(3, [34712])),
    "predictor without compression": page(2, 1, [8], 1, b"ab", t317=(3, [2])),
    "DNG": page(1, 1, [8], 1, b"a", t50706=(1, [1, 4, 0, 0])),
    "sub-directories": page(1, 1, [8], 1, b"a", t330=(4, [8])),
    "sensor data": page(1, 1, [8], 32803, b"a"),
    "preview first": page(1, 1, [8], 1, b"a", t254=(4, [1])),
    "mask page": page(1, 1, [8], 1, b"a", t254=(4, [4])),
}


@pytest.mark.parametrize("name", REFUSED)
def test_refused_forms(name):
    with pytest.raises(Unsupported):
        clean(build([REFUSED[name]]))


def test_refused_containers():
    ok = page(1, 1, [8], 1, b"a")
    with pytest.raises(Unsupported):
        clean(build([ok], head=b"CR\x02\x00"))
    with pytest.raises(Unsupported):
        clean(build([ok], magic=43))
    at = len(build([page(1, 1, [8], 1, b"a", t34665=(4, [0]))]))
    exif = struct.pack("<HHHII", 1, 37500, 7, 4, 0) + b"\0\0\0\0"
    with pytest.raises(Unsupported):
        clean(build([page(1, 1, [8], 1, b"a", t34665=(4, [at]))]) + exif)
    with pytest.raises(Unsupported):     # a "preview" as large as the picture may be a real page
        clean(build([ok, page(1, 1, [8], 1, b"b", t254=(4, [1]))]))


def test_broken_files_are_refused():
    good = build([page(64, 64, [8], 1, bytes(64 * 64))])
    for bad in (good[:6], good[:len(good) // 2], good[:4] + b"\xff\xff\xff\xff" + good[8:]):
        with pytest.raises(CleanError):
            clean(bad)
    loop = bytearray(build([page(1, 1, [8], 1, b"a")]))
    loop[-4:] = loop[4:8]
    with pytest.raises(CleanError):
        clean(bytes(loop))
    with pytest.raises(CleanError):     # strip data missing
        clean(build([page(64, 64, [8], 1, b"short")]))
    with pytest.raises(CleanError):     # corrupt compressed data
        clean(build([page(64, 64, [8], 1, b"not a deflate stream", t259=(3, [8]))]))
    with pytest.raises(CleanError):
        clean(build([page(60000, 60000, [8], 1, b"a")]))


def test_short_uncompressed_data_does_not_pull_in_what_follows_it():
    note = (2, b"CANARY " * 20 + b"\0")
    with pytest.raises(CleanError):
        clean(build([page(16, 4, [8], 1, b"ab", t270=note)]))
    two = page(4, 4, [8], 1, [b"a" * 4, b"b" * 12], t270=note)     # the total is enough, the first strip is not
    two["tags"][278] = (3, [2])
    with pytest.raises(CleanError):
        clean(build([two]))


def test_strip_outside_the_file_is_refused():
    data = build([page(4, 1, [1], 1, b"a", t259=(3, [4]), t279=(4, [10_000]))])
    with pytest.raises(CleanError):
        clean(data)


def test_later_page_orientation_is_applied():
    out = clean(build([page(1, 1, [8], 1, b"a"), page(3, 2, [8], 1, bytes(range(6)), t274=(3, [3]))]))
    assert pixels(out.data, 1)[2] == bytes(reversed(range(6)))


def test_layered_and_odd_ink_files_are_refused():
    with pytest.raises(Unsupported):
        clean(build([page(1, 1, [8], 1, b"a"), page(1, 1, [8], 1, b"b", t37724=(1, list(b"layers")))]))
    with pytest.raises(Unsupported):
        clean(build([page(1, 1, [8] * 4, 5, b"abcd", t332=(3, [2]))]))


def test_each_page_keeps_only_its_own_colour_profile():
    data = build([page(1, 1, [8, 8, 8], 2, b"abc", t34675=(1, list(b"PROFILE-ONE"))), page(1, 1, [8, 8, 8], 2, b"def")])
    out = clean(data, keep_icc=True)
    assert [34675 in p for p in tiff._walk(out.data)[1]] == [True, False]


def test_a_profile_shared_between_pages_is_never_reported_as_kept_and_lost():
    profile = bytes(range(256)) * 12
    one = page(1, 1, [8, 8, 8], 2, b"abc", t34675=(1, list(profile)))
    data = build([one])
    first = tiff._walk(data)[1][0]
    assert first[34675]
    # a second page whose profile entry points at the first page's copy, as a deduplicating writer stores it
    order_at = struct.unpack_from("<I", data, 4)[0]
    count = struct.unpack_from("<H", data, order_at)[0]
    entries = bytearray(data[order_at:order_at + 2 + 12 * count])
    second_at = len(data)
    data = bytearray(data)
    data[order_at + 2 + 12 * count:order_at + 6 + 12 * count] = struct.pack("<I", second_at)
    data = bytes(data) + bytes(entries) + bytes(4)
    with pytest.raises(Unsupported):
        clean(data, keep_icc=True)
    assert clean(data).data


def test_rotation_given_only_in_xmp_is_refused():
    def xmp(n):
        return (1, list(b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
                        b'<rdf:Description xmlns:tiff="http://ns.adobe.com/tiff/1.0/" tiff:Orientation="%d"/></rdf:RDF>'
                        b'</x:xmpmeta>' % n))
    with pytest.raises(Unsupported):
        clean(build([page(3, 2, [8], 1, bytes(range(6)), t700=xmp(3))]))
    assert pixels(clean(build([page(3, 2, [8], 1, bytes(range(6)), t700=xmp(1))])).data)[2] == bytes(range(6))


@pytest.mark.parametrize("bits,data,photo,spp", [("RGBA", b"SEC\0abc\xff", 2, 4), ("LA", b"S\0a\xff", 1, 2)])
def test_colour_under_transparent_pixels_is_cleared(bits, data, photo, spp):
    out = clean(build([page(2, 1, [8] * spp, photo, data, t338=(3, [2]))]))
    assert pixels(out.data)[2] == bytes(spp) + data[spp:]


def test_palette_of_the_wrong_length_is_refused():
    with pytest.raises(CleanError):
        clean(build([page(8, 1, [1], 3, b"\x5a", t320=(3, [0x4141] * 768))]))


def test_check_rejects_a_changed_output():
    data = build([page(3, 1, [8], 1, b"abc")])
    for bad in (build([page(3, 1, [8], 1, b"abd")]), build([page(3, 1, [8], 1, b"abc", t270=(2, b"x\0"))]),
                build([page(3, 1, [16], 1, b"a\0b\0c\0")]), build([page(3, 1, [8], 1, b"abc")] * 2)):
        with pytest.raises(CleanError):
            tiff.check_equivalent_tiff(data, bad)
