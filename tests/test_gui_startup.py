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
