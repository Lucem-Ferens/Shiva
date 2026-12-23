import os
from pathlib import Path

import pytest

from shiva import storage
from shiva.storage import assess

needs_nt = pytest.mark.skipif(os.name != "nt", reason="Windows-only detection")


@needs_nt
def test_assess_real_locations(tmp_path: Path):
    info = assess(tmp_path / "f.txt")
    # Virtual disks (CI runners) cannot answer the seek-penalty query; "unknown" is then the honest result.
    assert info.drive_kind in ("ssd", "hdd") or (
        info.drive_kind == "unknown" and "seek-penalty query failed" in info.notes)
    assert info.filesystem
    assert assess(Path(r"\\server\share\f.txt")).drive_kind == "network"


@needs_nt
def test_cloud_folder_detected_by_env_and_by_name(tmp_path: Path, monkeypatch):
    root = tmp_path / "MyCloud"; root.mkdir()
    monkeypatch.setenv("OneDrive", str(root))
    assert assess(root / "a" / "f.txt").cloud_provider == "OneDrive"
    assert assess(tmp_path / "Dropbox" / "f.txt").cloud_provider == "a cloud-sync folder"
    assert assess(tmp_path / "Documents" / "f.txt").cloud_provider is None


@needs_nt
def test_junction_into_cloud_folder_is_followed_to_real_location(tmp_path: Path, monkeypatch):
    import subprocess
    cloud = tmp_path / "Dropbox"; cloud.mkdir()
    link = tmp_path / "shortcut"
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(cloud)], capture_output=True)
    if r.returncode != 0:
        pytest.skip("cannot create junction")
    assert assess(link / "f.txt").cloud_provider is not None


@needs_nt
def test_fixed_drive_on_the_usb_bus_counts_as_removable(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(storage, "_drive_info", lambda r: (3, "FAT32"))
    monkeypatch.setattr(storage, "_bus_type", lambda d: storage._BUS_USB)
    monkeypatch.setattr(storage, "_has_seek_penalty", lambda d: (_ for _ in ()).throw(AssertionError("not asked")))
    info = assess(tmp_path / "f.txt")
    assert info.drive_kind == "removable"


@needs_nt
def test_fixed_drive_on_another_bus_still_asks_the_seek_penalty(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(storage, "_drive_info", lambda r: (3, "NTFS"))
    monkeypatch.setattr(storage, "_bus_type", lambda d: 17)         # NVMe
    monkeypatch.setattr(storage, "_has_seek_penalty", lambda d: False)
    assert assess(tmp_path / "f.txt").drive_kind == "ssd"
    monkeypatch.setattr(storage, "_bus_type", lambda d: None)       # not answered: unchanged behaviour
    monkeypatch.setattr(storage, "_has_seek_penalty", lambda d: None)
    assert assess(tmp_path / "f.txt").drive_kind == "unknown"


def test_detection_failure_never_blocks(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(storage, "_drive_info", lambda r: (_ for _ in ()).throw(OSError("boom")))
    info = assess(tmp_path / "f")
    assert info.drive_kind == "unknown" and any("detection error" in n for n in info.notes)
