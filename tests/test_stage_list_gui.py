"""The step list widget: planned names while running, recorded words after, hidden for a single step."""
import os

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"
pytest.importorskip("PySide6")

from PIL import Image  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from shiva import storage  # noqa: E402
from shiva.gui import MainWindow  # noqa: E402
from shiva.jobs import JobResult  # noqa: E402

QApplication.instance() or QApplication([])


def _items(box):
    return [box.list.item(i).text() for i in range(box.list.count())]


DONE = (("clean", "done"), ("encrypt", "done"), ("verify", "done"))


@pytest.fixture
def page(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "assess", lambda p: storage.StorageInfo(p, drive_kind="hdd", filesystem="exFAT"))
    w = MainWindow()
    f = tmp_path / "plain.png"; Image.new("RGB", (8, 8), "red").save(f)
    w.set_tab("clean")
    p = w.pages["clean"]
    w.add_paths([f]); w.wait_for_probes()
    yield w, p, f
    w._pool.shutdown(wait=False, cancel_futures=True)


def _one_pass(p):
    o = p.build_options(); o.encrypt = True
    p.set_running(p.run_rows(), o)


def test_running_shows_planned_names_without_state_words(page):
    _w, p, _f = page
    _one_pass(p)
    assert not p.runStages.isHidden()
    assert _items(p.runStages) == ["Clean metadata", "Encrypt", "Verify by trial decrypt"]
    assert p.runStages.list.accessibleName() == "Steps for plain.png"
    assert all(p.runStages.list.item(i).icon().isNull() for i in range(p.runStages.list.count()))
    p._stop_ticker()


def test_single_step_has_no_list(page):
    _w, p, f = page
    p.set_running(p.run_rows())
    assert p.runStages.isHidden() and p.resultStages.isHidden()
    p._stop_ticker()
    p.show_results([JobResult(f, True, "", stages=(("clean", "done"),))], [])
    assert p.resultStages.isHidden()


def test_results_show_recorded_words_and_hide_on_back(page):
    _w, p, f = page
    _one_pass(p)
    p.show_results([JobResult(f, True, "", stages=DONE)], [])
    assert _items(p.resultStages) == ["Clean metadata: Done", "Encrypt: Done", "Verify by trial decrypt: Done"]
    assert not p.resultStages.isHidden() and p.runStages.isHidden()
    assert p.resultStages.list.focusPolicy().name == "NoFocus"
    p.back_to_list()
    assert p.resultStages.isHidden() and p.runStages.isHidden()


def test_results_hidden_when_no_stage_began(page):
    _w, p, f = page
    _one_pass(p)
    r = JobResult(f, False, "", error_kind="error", stages=tuple((n, "not_started") for n, _s in DONE))
    p.show_results([r], [])
    assert p.resultStages.isHidden()
