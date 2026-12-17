"""Building the window shows nothing by itself: a widget made visible before it has a parent is a window of its own and
flashes on screen at startup."""
import os

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"
pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QObject  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from shiva.gui import MainWindow  # noqa: E402

QApplication.instance() or QApplication([])


def test_building_the_main_window_shows_no_window():
    shown = []

    class Spy(QObject):
        def eventFilter(self, obj, ev):
            if ev.type() == QEvent.Show and isinstance(obj, QWidget) and obj.isWindow():
                shown.append(f"{type(obj).__name__} {obj.objectName()}")
            return False

    app, spy = QApplication.instance(), Spy()
    app.installEventFilter(spy)
    try:
        w = MainWindow()
    finally:
        app.removeEventFilter(spy)
    w._pool.shutdown(wait=False, cancel_futures=True)
    assert shown == []


def test_no_widget_is_left_without_a_parent():
    """A label built but never put in a layout stays a window of its own, owned only by Python."""
    before = set(QApplication.topLevelWidgets())
    w = MainWindow()
    try:
        extra = [type(x).__name__ for x in set(QApplication.topLevelWidgets()) - before if x is not w]
        assert [n for n in extra if n != "QMenu"] == []
    finally:
        w._pool.shutdown(wait=False, cancel_futures=True); w.close()
