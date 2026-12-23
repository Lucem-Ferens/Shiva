"""One function writes every checked result: a new file, read back, never over an existing one, with the mark "from the internet"."""
import os
import sys

import pytest

from shiva import errors, output
from shiva.metadata import CleanError, runner
from shiva.ui_model import FAIL_TEXT

ntfs = pytest.mark.skipif(sys.platform != "win32", reason="alternate streams need NTFS")


def names(folder):
    return sorted(p.name for p in folder.iterdir())


def test_a_taken_name_gets_a_number(tmp_path):
    assert runner.write_new(b"one", tmp_path, "a.copy", ".pdf") == (tmp_path / "a.copy.pdf", False, True)
    assert runner.write_new(b"two", tmp_path, "a.copy", ".pdf") == (tmp_path / "a.copy (1).pdf", True, True)
    assert (tmp_path / "a.copy.pdf").read_bytes() == b"one" and names(tmp_path) == ["a.copy (1).pdf", "a.copy.pdf"]


def test_a_failed_rename_leaves_nothing(tmp_path, monkeypatch):
    def refuse(*_a):
        raise OSError("no")
    monkeypatch.setattr(output, "publish_numbered", refuse)
    with pytest.raises(OSError):
        runner.write_new(b"data", tmp_path, "a", ".pdf", zone=3)
    assert names(tmp_path) == []


def test_a_file_that_changes_after_the_rename_is_removed(tmp_path, monkeypatch):
    real = output.publish_numbered

    def spoil(*a):
        got = real(*a)
        with open(got[0], "r+b") as f:
            f.write(b"X")
        return got
    monkeypatch.setattr(output, "publish_numbered", spoil)
    with pytest.raises(CleanError, match="changed after"):
        runner.write_new(b"data", tmp_path, "a", ".pdf")
    assert names(tmp_path) == []


def test_a_file_that_cannot_be_read_back_is_named(tmp_path, monkeypatch):
    def locked(*_a):
        raise PermissionError("locked")
    monkeypatch.setattr(runner.Path, "read_bytes", locked)
    with pytest.raises(CleanError, match=r"a\.pdf was written") as e:
        runner.write_new(b"data", tmp_path, "a", ".pdf")
    assert errors.classify(e.value)[0] == errors.COPY_UNCHECKED in FAIL_TEXT and names(tmp_path) == ["a.pdf"]


@ntfs
def test_only_the_zone_number_is_taken_over(tmp_path):
    src = tmp_path / "in.pdf"
    src.write_bytes(b"x")
    with open(f"{src}{runner.ZONE}", "wb") as f:
        f.write(b"[ZoneTransfer]\r\nZoneId=3\r\nReferrerUrl=https://example.com/secret\r\nHostUrl=https://example.com/token\r\n")
    assert runner.zone_of(src) == 3
    new, _n, marked = runner.write_new(b"data", tmp_path, "out", ".pdf", zone=3)
    with open(f"{new}{runner.ZONE}", "rb") as f:
        assert f.read() == b"[ZoneTransfer]\r\nZoneId=3\r\n" and marked
    assert new.read_bytes() == b"data"


@ntfs
@pytest.mark.parametrize("raw", [b"", b"ZoneId=x", b"ZoneId=33", b"x" * 5000 + b"\nZoneId=3"])
def test_a_mark_that_cannot_be_read_is_none(tmp_path, raw):
    src = tmp_path / "in.pdf"
    src.write_bytes(b"x")
    with open(f"{src}{runner.ZONE}", "wb") as f:
        f.write(raw)
    assert runner.zone_of(src) is None


def test_no_mark(tmp_path):
    src = tmp_path / "in.pdf"
    src.write_bytes(b"x")
    assert runner.zone_of(src) is None and runner.zone_of(tmp_path / "missing") is None
    new, _n, _m = runner.write_new(b"data", tmp_path, "out", ".pdf")
    assert not os.path.exists(f"{new}{runner.ZONE}")
