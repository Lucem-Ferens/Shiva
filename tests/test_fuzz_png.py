"""Malformed-input tests for the PNG cleaner: whatever the bytes, the outcome is a cleaned result that
passed its own check, or CleanError / Unsupported. Never another exception, never a hang.

`tests/fuzz_support.py` holds the shared contract; samples that once broke a parser live in `tests/fuzz_corpus/`.
"""
from __future__ import annotations

import io
import struct
import zlib

import pytest
from hypothesis import given, strategies as st

PIL = pytest.importorskip("PIL")
from PIL import Image  # noqa: E402

from fuzz_support import FUZZ, assert_contract, corpus_files  # noqa: E402

SIG = b"\x89PNG\r\n\x1a\n"


def _base_png() -> bytes:
    im = Image.new("RGB", (24, 16))
    im.putdata([(x * 9 % 256, y * 15 % 256, (x + y) * 5 % 256) for y in range(16) for x in range(24)])
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


BASE = _base_png()


def _chunk(kind: bytes, body: bytes, crc: int | None = None) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) if crc is None else crc)


@st.composite
def mutated_png(draw):
    data = bytearray(BASE)
    for _ in range(draw(st.integers(0, 2))):
        op = draw(st.sampled_from(["flip", "cut", "insert", "huge_len", "dup"]))
        pos = draw(st.integers(8, max(8, len(data) - 1)))
        if op == "flip" and pos < len(data):
            data[pos] ^= draw(st.integers(1, 255))
        elif op == "cut":
            del data[pos:]
        elif op == "insert":
            kind = draw(st.one_of(st.sampled_from([b"tEXt", b"iTXt", b"zTXt", b"eXIf", b"iCCP", b"tIME", b"IDAT", b"PLTE", b"tRNS", b"acTL", b"IHDR"]),
                                  st.text("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ", min_size=4, max_size=4).map(str.encode)))
            body = draw(st.binary(max_size=64))
            crc = draw(st.one_of(st.none(), st.integers(0, 2**32 - 1)))
            data[pos:pos] = _chunk(kind, body, crc)
        elif op == "huge_len":
            data[pos:pos + 4] = struct.pack(">I", draw(st.sampled_from([0xFFFFFFFF, 0x7FFFFFFF, 1 << 30, 0])))
        else:
            data[pos:pos] = data[8:pos][:draw(st.integers(0, 200))]
    if draw(st.integers(0, 4)):     # four in five: most flips die at the checksum; a valid one lets the bytes reach the parsers behind it
        data = _fix_crcs(data)
    return bytes(data)


def _fix_crcs(data: bytearray) -> bytearray:
    pos = 8
    while pos + 12 <= len(data):
        (n,) = struct.unpack(">I", data[pos:pos + 4])
        end = pos + 8 + n
        if end + 4 > len(data):
            break
        data[end:end + 4] = struct.pack(">I", zlib.crc32(bytes(data[pos + 4:end])))
        pos = end + 4
    return data


@FUZZ
@given(mutated_png())
def test_mutated_png(data):
    assert_contract("png", data)


@FUZZ
@given(st.binary(max_size=2048))
def test_random_bytes_after_signature(tail):
    assert_contract("png", SIG + tail)


@FUZZ
@given(st.integers(0, len(BASE)))
def test_every_truncation(n):
    assert_contract("png", BASE[:n])


@pytest.mark.parametrize("path", corpus_files("png"), ids=lambda p: p.name)
def test_corpus_sample(path):
    assert_contract("png", path.read_bytes())
