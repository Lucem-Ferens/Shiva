"""Lossless WAV metadata cleaner (byte-level RIFF chunk whitelist, no re-encoding).

Everything is done on bytes in memory. Only the `fmt ` chunk, the optional `fact` chunk and the `data` chunk are
kept, byte for byte; every other chunk (LIST/INFO, bext, iXML, id3, XMP, cart, DISP, JUNK/PAD, cue, smpl, unknown
ones) is dropped and reported. The RIFF size is rewritten. RF64/BW64, truncated or inconsistent files are refused
instead of being copied through.
"""
from __future__ import annotations

import hashlib
import struct

from . import CleanError, CleanOutcome, Unsupported

FORMATS = ("wav",)
_MAX_BYTES = 512 * 1024 * 1024
_MAX_CHUNKS = 100_000
_MAX_FMT = 1024
_TAIL_SLACK = 16   # bytes after the RIFF container that are reported, not refused
_KEEP = (b"fmt ", b"fact", b"data")

_NAMES = {
    b"bext": "BWF broadcast extension (bext)",
    b"ixml": "iXML",
    b"id3 ": "ID3 tag",
    b"_pmx": "XMP",
    b"xmp ": "XMP",
    b"cart": "broadcast automation data (cart)",
    b"disp": "display name (DISP)",
    b"junk": "padding chunks",
    b"pad ": "padding chunks",
}


# Chunks that change how samplers and editors play or edit the file: dropped, and counted as content changes.
_PLAYBACK = {
    b"cue ": "cue points",
    b"smpl": "sampler loop data (smpl)",
    b"inst": "instrument data (inst)",
    b"acid": "ACID loop data",
}


def _note(lst: list[str], item: str) -> None:
    if item not in lst:
        lst.append(item)


def sniff(data: bytes) -> str | None:
    """Identify by content: 'wav' (also for RF64/BW64, which clean_wav then refuses with a reason) or None."""
    if len(data) >= 12 and data[:4] in (b"RIFF", b"RF64", b"BW64") and data[8:12] == b"WAVE":
        return "wav"
    return None


def _parse(data: bytes) -> tuple[list[tuple[bytes, int, int]], int]:
    """Return ([(id, payload start, payload size)], end of the RIFF container). Raises CleanError on any irregularity."""
    n = len(data)
    if sniff(data) is None:
        raise CleanError("Not a WAV file")
    if data[:4] != b"RIFF":
        raise Unsupported("RF64/BW64 WAV files (over 4 GB) are not supported")
    end = 8 + struct.unpack_from("<I", data, 4)[0]
    if end > n:
        raise CleanError("WAV file is truncated (the header claims %d bytes, the file has %d)" % (end, n))
    if end < 12:
        raise CleanError("WAV header size is invalid")
    chunks: list[tuple[bytes, int, int]] = []
    pos = 12
    while pos < end:
        if len(chunks) >= _MAX_CHUNKS:
            raise CleanError("WAV file has too many chunks")
        if pos + 8 > end:
            raise CleanError("WAV file has a truncated chunk header")
        cid = data[pos:pos + 4]
        if any(b < 0x20 or b > 0x7E for b in cid):
            raise CleanError("WAV file has a malformed chunk header")
        size = struct.unpack_from("<I", data, pos + 4)[0]
        start = pos + 8
        if start + size > end:
            raise CleanError("WAV chunk '%s' is larger than the file" % cid.decode("ascii"))
        chunks.append((cid, start, size))
        pos = start + size
        if size & 1 and pos < end:
            pos += 1   # pad byte (a missing pad after the last chunk is tolerated)
    return chunks, end


def _layout(data: bytes) -> tuple[tuple[int, int], tuple[int, int] | None, tuple[int, int], list[tuple[bytes, int, int]], int]:
    """Validate and return (fmt span, fact span or None, data span, all chunks, end of RIFF)."""
    chunks, end = _parse(data)
    spans: dict[bytes, tuple[int, int]] = {}
    for cid, start, size in chunks:
        if cid in _KEEP:
            if cid in spans:
                raise CleanError("WAV file has more than one '%s' chunk" % cid.decode("ascii"))
            spans[cid] = (start, size)
    if b"fmt " not in spans:
        raise CleanError("WAV file has no fmt chunk")
    if b"data" not in spans:
        raise CleanError("WAV file has no data chunk")
    fs, fsize = spans[b"fmt "]
    if fsize < 16 or fsize > _MAX_FMT:
        raise CleanError("WAV fmt chunk has an invalid size")
    tag = struct.unpack_from("<H", data, fs)[0]
    cb = struct.unpack_from("<H", data, fs + 16)[0] if fsize >= 18 else None
    if tag == 0xFFFE:
        ok = fsize == 40 and cb == 22
    elif tag in (1, 3):
        ok = fsize == 16 or (fsize == 18 and cb == 0)
    elif tag in (6, 7):
        ok = fsize == 16 or (cb is not None and fsize == 18 + cb)
    else:
        ok = cb is not None and fsize == 18 + cb
    if not ok:
        raise CleanError("WAV fmt chunk has extra or inconsistent bytes for its format")
    if b"fact" in spans and spans[b"fact"][1] != 4:
        raise CleanError("WAV fact chunk has an invalid size")
    if spans[b"data"][1] == 0xFFFFFFFF:
        raise CleanError("WAV data chunk has an unknown (streaming) size")
    return spans[b"fmt "], spans.get(b"fact"), spans[b"data"], chunks, end


def _chunk(cid: bytes, payload) -> list:
    out: list = [cid + struct.pack("<I", len(payload)), payload]
    if len(payload) & 1:
        out.append(b"\0")
    return out


def _assemble(data: bytes, fmt, fact, dat) -> bytes:
    mv = memoryview(data)
    parts: list = []
    parts += _chunk(b"fmt ", mv[fmt[0]:fmt[0] + fmt[1]])
    if fact is not None:
        parts += _chunk(b"fact", mv[fact[0]:fact[0] + fact[1]])
    parts += _chunk(b"data", mv[dat[0]:dat[0] + dat[1]])
    body = b"WAVE" + b"".join(parts)
    if len(body) + 8 > 0xFFFFFFFF:
        raise CleanError("WAV file is too large")
    return b"RIFF" + struct.pack("<I", len(body)) + body


def clean_wav(data: bytes, fmt: str = "wav", **options) -> CleanOutcome:
    """Keep fmt, fact and data unchanged; drop every other chunk. `options` is accepted for dispatcher symmetry and ignored."""
    data = bytes(data)
    if fmt != "wav":
        raise Unsupported("Unsupported audio format: %s" % fmt)
    if len(data) > _MAX_BYTES:
        raise CleanError("WAV file is too large to clean in memory")
    fspan, factspan, dspan, chunks, end = _layout(data)
    out = CleanOutcome(data=b"")
    for cid, start, size in chunks:
        if cid in _KEEP:
            continue
        low = cid.lower()
        if low == b"list":
            if data[start:start + 4] == b"INFO":
                _note(out.removed, "LIST/INFO tags")
            else:
                _note(out.removed, "LIST labels and notes (adtl)")
                _note(out.content_changed, "LIST labels and notes (adtl)")
        elif low in _PLAYBACK:
            _note(out.removed, _PLAYBACK[low])
            _note(out.content_changed, _PLAYBACK[low])
        elif low in _NAMES:
            _note(out.removed, _NAMES[low])
        else:
            _note(out.removed, "unknown chunks")
    tail = len(data) - end
    if tail > 0:
        if tail > _TAIL_SLACK:
            raise CleanError("WAV file has %d bytes after the audio data (a hidden tag or damage). "
                             "The file was not changed." % tail)
        _note(out.removed, "unknown data after the audio stream")
        _note(out.content_changed, "unknown data after the audio stream")
    out.data = _assemble(data, fspan, factspan, dspan)
    return out


def _digest(data: bytes, span: tuple[int, int]) -> str:
    return hashlib.sha256(memoryview(data)[span[0]:span[0] + span[1]]).hexdigest()


def check_equivalent_wav(original: bytes, cleaned: bytes, fmt: str = "wav") -> None:
    """Raise CleanError unless `cleaned` re-parses, holds only fmt/fact/data, and has the original's fmt bytes and data hash."""
    original, cleaned = bytes(original), bytes(cleaned)
    if fmt != "wav":
        raise Unsupported("Unsupported audio format: %s" % fmt)
    if sniff(cleaned) != "wav":
        raise CleanError("Cleaned file is not valid WAV")
    cf, cfact, cd, cchunks, cend = _layout(cleaned)
    if cend != len(cleaned):
        raise CleanError("Cleaned WAV has data after the RIFF container")
    ids = [c[0] for c in cchunks]
    if any(i not in _KEEP for i in ids) or ids != [b"fmt "] + ([b"fact"] if cfact else []) + [b"data"]:
        raise CleanError("Cleaned WAV still has chunks other than fmt, fact and data")
    of, ofact, od, _oc, _oe = _layout(original)
    if original[of[0]:of[0] + of[1]] != cleaned[cf[0]:cf[0] + cf[1]]:
        raise CleanError("Cleaned WAV fmt chunk differs from the original")
    if (ofact is None) != (cfact is None) or (
            ofact is not None and cfact is not None
            and original[ofact[0]:ofact[0] + 4] != cleaned[cfact[0]:cfact[0] + 4]):
        raise CleanError("Cleaned WAV fact chunk differs from the original")
    if od[1] != cd[1] or _digest(original, od) != _digest(cleaned, cd):
        raise CleanError("Cleaned WAV audio data differs from the original")
