"""The cleaning worker sees the file only after Windows has applied its limits; if a limit fails, cleaning stops."""
import os
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

from shiva import sandbox, winjob
from shiva.metadata import CleanError, runner

needs_nt = pytest.mark.skipif(os.name != "nt", reason="Windows job objects")


def _jpeg(path: Path) -> None:
    Image.new("RGB", (8, 8), (1, 2, 3)).save(path, "JPEG")


def test_cleaning_stops_before_reading_the_file_when_the_helper_cannot_be_contained(tmp_path, monkeypatch):
    src = tmp_path / "a.jpg"; _jpeg(src)

    def refused(*a, **k):
        raise OSError("refused")
    monkeypatch.setattr(sandbox, "start", refused)
    with pytest.raises(CleanError, match="safety limits"):
        runner.clean_file(src, isolated=False)
    with pytest.raises(CleanError, match="could not be isolated"):
        runner.clean_file(src)
    assert [p.name for p in tmp_path.iterdir()] == ["a.jpg"]


@needs_nt
def test_contained_worker_still_cleans(tmp_path):
    src = tmp_path / "a.jpg"; _jpeg(src)
    assert runner.clean_file(src).output.exists()


@needs_nt
def test_a_process_assigned_to_the_kill_on_close_job_is_reported_as_in_a_job():
    p = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
    try:
        assert winjob.adopt(p) is True and winjob.in_job(p) is True
    finally:
        p.kill(); p.wait()
