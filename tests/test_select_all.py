"""The select-all box in the file list header: it mirrors the row selection and skips rows that are not supported."""
import os

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"
pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from shiva.gui import MainWindow, widgets  # noqa: E402


@pytest.fixture
def w(monkeypatch):
    from shiva import storage
    monkeypatch.setattr(storage, "assess", lambda p: storage.StorageInfo(p, drive_kind="hdd", filesystem="exFAT"))
    win = MainWindow()
    yield win
    win._pool.shutdown(wait=False, cancel_futures=True)


def _page(w, tmp_path, names):
    paths = []
    for n in names:
        p = tmp_path / n; p.write_bytes(b"x"); paths.append(p)
    w.add_paths(paths, "encrypt"); w.wait_for_probes(); w.set_tab("encrypt")
    w.resize(960, 700); w.show(); QApplication.processEvents()
    pg = w.pages["encrypt"]
    return pg.fileTable, pg.fileTable.horizontalHeader()


def _selected(t):
    return sorted(i.row() for i in t.selectionModel().selectedRows())


def test_header_box_follows_the_selection(w, tmp_path):
    t, h = _page(w, tmp_path, ["a.txt", "b.txt", "c.txt"])
    assert isinstance(h, widgets.SelectAllHeader)
    assert h.state() == Qt.Unchecked
    t.selectRow(0); QApplication.processEvents()
    assert h.state() == Qt.PartiallyChecked
    t.selectAll(); QApplication.processEvents()
    assert h.state() == Qt.Checked


def test_click_selects_all_then_clears(w, tmp_path):
    t, h = _page(w, tmp_path, ["a.txt", "b.txt"])
    centre = h.box_rect().center()
    QTest.mouseClick(h.viewport(), Qt.LeftButton, Qt.NoModifier, centre)   # press and release
    assert _selected(t) == [0, 1] and h.state() == Qt.Checked
    assert w.pages["encrypt"].removeSelectedBtn.isEnabled()
    QTest.mouseClick(h.viewport(), Qt.LeftButton, Qt.NoModifier, centre)
    assert _selected(t) == [] and h.state() == Qt.Unchecked


def test_partial_click_selects_all(w, tmp_path):
    t, h = _page(w, tmp_path, ["a.txt", "b.txt"])
    t.selectRow(1); QApplication.processEvents()
    h.toggle()
    assert _selected(t) == [0, 1]


def test_unsupported_rows_are_skipped(w, tmp_path):
    t, h = _page(w, tmp_path, ["a.txt", "b.age"])     # b.age is not supported when encrypting
    skip = [i for i in range(t.rowCount()) if t.item(i, 0).data(widgets.StatusDelegate.ROLE)]
    assert len(skip) == 1
    h.toggle()
    assert _selected(t) == [i for i in range(2) if i not in skip]
    assert h.state() == Qt.Checked


def test_click_outside_the_box_does_not_toggle(w, tmp_path):
    t, h = _page(w, tmp_path, ["a.txt"])
    far = QPoint(h.sectionViewportPosition(1) + 40, h.height() // 2)
    QTest.mousePress(h.viewport(), Qt.LeftButton, Qt.NoModifier, h.box_rect().center())
    QTest.mouseRelease(h.viewport(), Qt.LeftButton, Qt.NoModifier, far)
    assert _selected(t) == [] and h.state() == Qt.Unchecked      # released away from the box: nothing happens


def test_empty_list_box_does_nothing(w):
    pg = w.pages["encrypt"]
    h = pg.fileTable.horizontalHeader()
    h.toggle()
    assert h.state() == Qt.Unchecked


def test_label_indent_does_not_depend_on_the_token_sheet(w):
    """In Windows High Contrast no token sheet is applied: the header keeps the label clear of the box by itself."""
    h = w.pages["encrypt"].fileTable.horizontalHeader()
    assert f"padding-left: {h.PAD}px" in h.styleSheet()
    assert h.box_rect().right() < h.sectionViewportPosition(0) + h.PAD
