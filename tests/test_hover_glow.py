"""The push-button hover glow: grows on hover, shrinks on leave, skipped on links, segments and disabled buttons."""
import gc
import os

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"
pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent  # noqa: E402
from PySide6.QtGui import QCursor  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from shiva.gui import widgets  # noqa: E402


@pytest.fixture
def app(monkeypatch):
    a = QApplication.instance() or QApplication([])
    monkeypatch.setattr(widgets, "animations_enabled", lambda: False)     # jump; the CI runner has animations off
    monkeypatch.setattr(widgets, "high_contrast_active", lambda: False)
    gc.collect()                    # setStyle re-polishes every live widget: free leftovers of earlier tests first
    a.setStyle(widgets._TokenStyle("dark"))
    QCursor.setPos(5000, 5000)      # keep the pointer off the test buttons: only the events the tests send count
    yield a
    gc.collect()
    a.setStyle("Fusion")


def _button(app, text="Go"):
    b = QPushButton(text); b.resize(120, 32); b.show(); app.processEvents()
    return b


def _send(b, kind):
    QApplication.sendEvent(b, QEvent(kind))
    QApplication.processEvents()


def _glow_pixels(b):
    """Number of pixels that differ between the button grabbed with the glow and without it."""
    g = widgets.glow_of(b)
    on = b.grab().toImage()
    saved = g.progress; g.progress = 0.0; g.update(); QApplication.processEvents()
    off = b.grab().toImage()
    g.progress = saved; g.update(); QApplication.processEvents()
    return sum(1 for x in range(0, on.width(), 4) for y in range(0, on.height(), 4) if on.pixel(x, y) != off.pixel(x, y))


def test_glow_is_made_on_the_first_hover_only(app):
    b = _button(app)
    assert widgets.glow_of(b) is None
    _send(b, QEvent.Enter)
    g = widgets.glow_of(b)
    assert isinstance(g, widgets._HoverGlow)
    _send(b, QEvent.Leave); _send(b, QEvent.Enter)
    assert widgets.glow_of(b) is g


def test_restyling_the_application_keeps_buttons_alive(app):
    b = _button(app); _send(b, QEvent.Enter)
    gc.collect(); app.setStyle(widgets._TokenStyle("light")); app.processEvents()
    _send(b, QEvent.Leave)
    assert widgets.glow_of(b).progress == 0.0


def test_enter_grows_and_leave_shrinks(app):
    b = _button(app)
    _send(b, QEvent.Enter)
    assert widgets.glow_of(b).progress == 1.0
    assert _glow_pixels(b) > 0
    _send(b, QEvent.Leave)
    assert widgets.glow_of(b).progress == 0.0


def test_disabled_button_shows_no_glow(app):
    b = _button(app); b.setEnabled(False)
    _send(b, QEvent.Enter)
    assert widgets.glow_of(b) is None


def test_disabling_while_hovered_clears_the_glow(app):
    b = _button(app)
    _send(b, QEvent.Enter)
    b.setEnabled(False); QApplication.processEvents()
    assert widgets.glow_of(b).progress == 0.0


def test_links_and_segments_paint_nothing(app):
    link = widgets.link_button(_button(app, "Learn more"))
    seg = _button(app, "Encrypt"); seg.setProperty("segment", True)
    for b in (link, seg):
        _send(b, QEvent.Enter)
        assert widgets.glow_of(b) is None, b.text()


def test_overlay_follows_the_button_size(app):
    b = _button(app); _send(b, QEvent.Enter); b.resize(200, 40); QApplication.processEvents()
    assert widgets.glow_of(b).size() == b.size()


def _blend(fg: str, bg: str, a: float) -> str:
    f = [int(fg[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(bg[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x * a + y * (1 - a)):02X}" for x, y in zip(f, b))


def test_label_stays_readable_at_the_centre_of_the_glow():
    """Hover fill plus the glow at full strength (25 % of the text colour) under the label."""
    from shiva import tokens
    for theme, c in tokens.COLORS.items():
        for text, fill in (("text", "surface-hover"), ("on-primary", "primary-hover"), ("on-error", "error-hover")):
            assert tokens.contrast(c[text], _blend(c[text], c[fill], 0.25)) >= 4.5, (theme, text)
