"""Check box drawing: the animation progress follows the checked state, and drawing without a widget does not fail."""
import gc
import os

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"
pytest.importorskip("PySide6")

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtGui import QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication, QStyle, QStyleOptionButton  # noqa: E402

from shiva.gui import widgets  # noqa: E402
from shiva.gui.widgets import WrapCheckBox, _TokenStyle  # noqa: E402

app = QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def token_style():
    # setStyle re-polishes every live widget, calling the Python polish; collect leftover windows of earlier test files
    # first, or the garbage collector can free one in the middle of that walk (access violation).
    style = _TokenStyle("light")
    gc.collect()
    app.setStyle(style)
    yield style
    gc.collect()
    app.setStyle("Fusion")


def _wait(ms: int) -> None:
    QTimer.singleShot(ms, app.quit)
    app.exec()


def test_checked_before_show_starts_complete():
    box = WrapCheckBox("x"); box.setChecked(True); box.show()
    assert box._check_anim.progress == 1.0
    box.close()


def test_hidden_box_jumps_to_the_target():
    box = WrapCheckBox("x"); box.ensurePolished()
    box.setChecked(True)
    assert box._check_anim.progress == 1.0
    box.setChecked(False)
    assert box._check_anim.progress == 0.0


def test_visible_box_animates_and_ends_on_the_state():
    box = WrapCheckBox("x"); box.show()
    box.setChecked(True); box.setChecked(False); box.setChecked(True)      # toggled while animating
    _wait(400)
    assert box._check_anim.progress == 1.0
    box.setChecked(False)
    _wait(400)
    assert box._check_anim.progress == 0.0
    box.close()


def test_no_animation_when_the_system_has_it_off(monkeypatch):
    monkeypatch.setattr(widgets, "animations_enabled", lambda: False)
    box = WrapCheckBox("x"); box.show()
    box.setChecked(True)
    assert box._check_anim.progress == 1.0
    box.close()


def test_drawing_without_a_widget_does_not_fail(token_style):
    img = QImage(24, 24, QImage.Format_ARGB32)
    p = QPainter(img)
    opt = QStyleOptionButton(); opt.rect = img.rect(); opt.state = QStyle.State_Enabled | QStyle.State_On
    token_style.drawPrimitive(QStyle.PE_IndicatorCheckBox, opt, p, None)
    p.end()
