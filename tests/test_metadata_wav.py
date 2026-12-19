"""WAV cleaner: byte-level chunk whitelist."""
import io
import struct
import wave

import pytest

from shiva.metadata import CleanError, wav

PCM = bytes(range(256)) * 8


def chunk(cid: bytes, payload: bytes, pad: bool = True) -> bytes:
    out = cid + struct.pack("<I", len(payload)) + payload
    return out + (b"\0" if len(payload) & 1 and pad else b"")


def riff(*chunks: bytes, size: int | None = None, magic: bytes = b"RIFF") -> bytes:
    body = b"WAVE" + b"".join(chunks)
    return magic + struct.pack("<I", len(body) if size is None else size) + body


def fmt16(channels=1, rate=8000, bits=16) -> bytes:
    align = channels * bits // 8
    return chunk(b"fmt ", struct.pack("<HHIIHH", 1, channels, rate, rate * align, align, bits))


def fmt_ext() -> bytes:
    guid = b"\x01\x00\x00\x00\x00\x00\x10\x00\x80\x00\x00\xaa\x00\x38\x9b\x71"
    payload = struct.pack("<HHIIHH", 0xFFFE, 1, 48000, 48000 * 3, 3, 24) + struct.pack("<HHI", 22, 24, 4) + guid
    return chunk(b"fmt ", payload)


def stdlib_wav(frames=b"\x01\x00" * 100) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(frames)
    return buf.getvalue()


def dirty() -> bytes:
    return riff(
        chunk(b"JUNK", b"\0" * 28),
        chunk(b"bext", b"Originator" + b"\0" * 300),
        fmt16(),
        chunk(b"LIST", b"INFO" + chunk(b"IART", b"Alice\0")),
        chunk(b"iXML", b"<BWFXML>secret</BWFXML>"),
        chunk(b"id3 ", b"ID3\x03\x00\x00\x00\x00\x00\x00TIT2"),
        chunk(b"_PMX", b"<x:xmpmeta/>"),
        chunk(b"data", PCM),
        chunk(b"cart", b"x" * 8),
        chunk(b"zzzz", b"abc"),
    )


def test_sniff():
    assert wav.sniff(stdlib_wav()) == "wav"
    assert wav.sniff(riff(fmt16(), chunk(b"data", PCM), magic=b"RF64")) == "wav"
    assert wav.sniff(b"RIFF\0\0\0\0WEBPVP8 ") is None
    assert wav.sniff(b"") is None


def test_clean_stdlib_wav_is_identity():
    src = stdlib_wav()
    out = wav.clean_wav(src)
    assert out.data == src and out.removed == []
    wav.check_equivalent_wav(src, out.data)


def test_dirty_file_cleaned():
    src = dirty()
    out = wav.clean_wav(src, "wav")
    wav.check_equivalent_wav(src, out.data)
    for needle in (b"Alice", b"Originator", b"secret", b"ID3", b"xmpmeta", b"cart", b"zzzz", b"JUNK", b"LIST"):
        assert needle not in out.data
    assert out.data == riff(fmt16(), chunk(b"data", PCM))
    for item in ("LIST/INFO tags", "iXML", "ID3 tag", "XMP", "broadcast automation data (cart)", "padding chunks", "unknown chunks",
                 "BWF broadcast extension (bext)"):
        assert item in out.removed
    assert not out.content_changed
    with wave.open(io.BytesIO(out.data)) as w:
        assert w.readframes(10**6) == PCM


def test_extensible_24bit_and_fact_kept():
    src = riff(fmt_ext(), chunk(b"fact", struct.pack("<I", 7)), chunk(b"LIST", b"INFOxxxx"), chunk(b"data", b"\x01\x02\x03" * 10))
    out = wav.clean_wav(src)
    assert out.data == riff(fmt_ext(), chunk(b"fact", struct.pack("<I", 7)), chunk(b"data", b"\x01\x02\x03" * 10))
    wav.check_equivalent_wav(src, out.data)


def test_odd_size_chunks():
    src = riff(fmt16(), chunk(b"LIST", b"INFOabc"), chunk(b"data", b"\x01\x02\x03"))
    out = wav.clean_wav(src)
    assert out.data == riff(fmt16(), chunk(b"data", b"\x01\x02\x03"))
    assert len(out.data) % 2 == 0
    wav.check_equivalent_wav(src, out.data)


def test_missing_pad_on_last_chunk_tolerated():
    src = riff(fmt16(), chunk(b"data", b"\x01\x02\x03", pad=False))
    out = wav.clean_wav(src)
    wav.check_equivalent_wav(src, out.data)
    assert out.data.endswith(b"\x01\x02\x03\0")


def test_data_before_fmt_reordered():
    src = riff(chunk(b"data", PCM), fmt16())
    out = wav.clean_wav(src)
    assert out.data == riff(fmt16(), chunk(b"data", PCM))
    wav.check_equivalent_wav(src, out.data)


def test_small_trailing_data_reported_large_refused():
    src = riff(fmt16(), chunk(b"data", PCM)) + b"abcd"
    out = wav.clean_wav(src)
    assert "unknown data after the audio stream" in out.content_changed
    wav.check_equivalent_wav(src, out.data)
    with pytest.raises(CleanError):
        wav.clean_wav(src + b"x" * 200)


def test_truncated_refused():
    src = riff(fmt16(), chunk(b"data", PCM))
    for cut in (5, 11, 30, len(src) - 1):
        with pytest.raises(CleanError):
            wav.clean_wav(src[:cut])


@pytest.mark.parametrize("bad", [
    riff(fmt16(), chunk(b"data", PCM), size=4),                       # size too small -> header truncated chunk
    riff(fmt16(), chunk(b"data", PCM), size=0xFFFFFFF0),              # huge RIFF size
    riff(fmt16(), b"data" + struct.pack("<I", 0xFFFFFFFE) + PCM),     # huge chunk size
    riff(fmt16(), b"data" + struct.pack("<I", 0xFFFFFFFF) + PCM),     # streaming size
    riff(chunk(b"data", PCM)),                                        # no fmt
    riff(fmt16()),                                                    # no data
    riff(fmt16(), fmt16(), chunk(b"data", PCM)),                      # duplicate fmt
    riff(fmt16(), chunk(b"data", PCM), chunk(b"data", PCM)),          # duplicate data
    riff(chunk(b"fmt ", b"\0" * 8), chunk(b"data", PCM)),             # short fmt
    riff(chunk(b"fmt ", struct.pack("<HHIIHHH", 1, 1, 8000, 16000, 2, 16, 5) + b"\0" * 2), chunk(b"data", PCM)),  # cb mismatch
    riff(fmt16(), b"\x01\x02\x03\x04" + struct.pack("<I", 0) + chunk(b"data", PCM)),  # non-ASCII chunk id
    riff(fmt16(), chunk(b"fact", b"\0" * 8), chunk(b"data", PCM)),    # bad fact size
])
def test_malformed_refused(bad):
    with pytest.raises(CleanError):
        wav.clean_wav(bad)


@pytest.mark.parametrize("magic", [b"RF64", b"BW64"])
def test_rf64_refused(magic):
    src = riff(chunk(b"ds64", b"\0" * 28), fmt16(), chunk(b"data", PCM), size=0xFFFFFFFF, magic=magic)
    with pytest.raises(wav.Unsupported):
        wav.clean_wav(src)


def test_not_wav_refused():
    with pytest.raises(CleanError):
        wav.clean_wav(b"RIFF\0\0\0\0WEBPVP8 ")
    with pytest.raises(CleanError):
        wav.clean_wav(stdlib_wav(), "mp3")


def test_many_tiny_chunks_capped():
    src = riff(fmt16(), *[chunk(b"JUNK", b"") for _ in range(wav._MAX_CHUNKS + 1)], chunk(b"data", PCM))
    with pytest.raises(CleanError):
        wav.clean_wav(src)


def test_check_rejects_tampering():
    src = dirty()
    good = wav.clean_wav(src).data
    wav.check_equivalent_wav(src, good)
    # payload changed
    with pytest.raises(CleanError):
        wav.check_equivalent_wav(src, riff(fmt16(), chunk(b"data", PCM[:-2] + b"\xff\xff")))
    # fmt changed
    with pytest.raises(CleanError):
        wav.check_equivalent_wav(src, riff(fmt16(rate=44100), chunk(b"data", PCM)))
    # metadata chunk left behind
    with pytest.raises(CleanError):
        wav.check_equivalent_wav(src, riff(fmt16(), chunk(b"LIST", b"INFOxxxx"), chunk(b"data", PCM)))
    # trailing bytes
    with pytest.raises(CleanError):
        wav.check_equivalent_wav(src, good + b"x")
    # not WAV
    with pytest.raises(CleanError):
        wav.check_equivalent_wav(src, b"nope")


def test_playback_chunks_named_and_content_changed():
    src = riff(fmt16(), chunk(b"cue ", b"\0" * 4), chunk(b"smpl", b"\0" * 36), chunk(b"inst", b"\0" * 7),
               chunk(b"acid", b"\0" * 24), chunk(b"LIST", b"adtllabl"), chunk(b"data", PCM))
    out = wav.clean_wav(src)
    wav.check_equivalent_wav(src, out.data)
    names = ["cue points", "sampler loop data (smpl)", "instrument data (inst)", "ACID loop data",
             "LIST labels and notes (adtl)"]
    for n in names:
        assert n in out.removed and n in out.content_changed
    assert "unknown chunks" not in out.removed


def _fmt_payload(tag, extra=b"", size=16):
    return struct.pack("<HHIIHH", tag, 1, 8000, 16000, 2, 16) + extra


def test_fmt_layouts_accepted():
    for payload in (_fmt_payload(1), _fmt_payload(1, b"\0\0"), _fmt_payload(3), _fmt_payload(3, b"\0\0"),
                    _fmt_payload(0x55, struct.pack("<H", 12) + b"\0" * 12), _fmt_payload(7)):
        src = riff(chunk(b"fmt ", payload), chunk(b"data", PCM))
        wav.check_equivalent_wav(src, wav.clean_wav(src).data)
    src = riff(fmt_ext(), chunk(b"data", PCM))
    wav.check_equivalent_wav(src, wav.clean_wav(src).data)


@pytest.mark.parametrize("payload", [
    _fmt_payload(1, b"\0\0\0\0"),                      # PCM with hidden extra bytes
    _fmt_payload(1, struct.pack("<H", 2) + b"hi"),     # PCM with cbSize != 0
    _fmt_payload(3, b"secret"),                        # float with extra bytes
    _fmt_payload(0x55, struct.pack("<H", 4) + b"\0" * 9),  # cb mismatch on other tag
    _fmt_payload(0x55),                                # other tag without cbSize
    _fmt_payload(0xFFFE, struct.pack("<H", 22) + b"\0" * 22 + b"x"),  # extensible, 41 bytes
    _fmt_payload(0xFFFE, struct.pack("<H", 6) + b"\0" * 6),          # extensible, wrong cbSize
])
def test_fmt_extra_bytes_refused(payload):
    with pytest.raises(CleanError):
        wav.clean_wav(riff(chunk(b"fmt ", payload), chunk(b"data", PCM)))


def test_wav_inside_zip_is_cleaned():
    import zipfile

    from shiva.metadata import zipclean
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("a.wav", dirty())
    out = zipclean.clean_zip(buf.getvalue())
    zipclean.check_equivalent_zip(buf.getvalue(), out.data)
    with zipfile.ZipFile(io.BytesIO(out.data)) as zf:
        cleaned = zf.read("a.wav")
    assert b"LIST" not in cleaned and wav.sniff(cleaned) == "wav"
