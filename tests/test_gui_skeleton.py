"""Offscreen tests of the page skeleton: header, fixed table, footer row, wrapping check boxes, narrow columns."""
import os

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QScrollArea  # noqa: E402

from shiva import tokens  # noqa: E402
from shiva import ui_model as m  # noqa: E402
from shiva.gui import MainWindow  # noqa: E402
from shiva.gui.widgets import WrapCheckBox  # noqa: E402

QApplication.instance() or QApplication([])


@pytest.fixture
def w():
    win = MainWindow(); win.nav["clean"].setChecked(True)
    win.resize(960, 640); win.show(); QApplication.processEvents()
    yield win
    win._pool.shutdown(wait=False, cancel_futures=True)


def test_header_has_title_and_scope_per_tab(w):
    for tab in m.TABS:
        pg = w.pages[tab]
        assert pg.pageTitle.objectName() == "pageTitle" and pg.pageScope.objectName() == "pageScope"
        title, scope = m.TITLES[tab]
        assert pg.pageTitle.text() == title and pg.pageScope.text() == scope
        assert pg.pageTitle.focusPolicy().name == "NoFocus" and pg.pageScope.focusPolicy().name == "NoFocus"
        assert w.nav[tab].accessibleName().startswith(title)


def test_table_is_not_inside_the_scroll_area(w):
    for pg in w.pages.values():
        for t in (pg.fileTable, pg.resultTable):
            anc, p = [], t.parentWidget()
            while p is not None:
                anc.append(p); p = p.parentWidget()
            assert not any(isinstance(a, QScrollArea) for a in anc)
        assert pg.optionsScroll.isAncestorOf(pg.pwBlock) and not pg.optionsScroll.isAncestorOf(pg.view)


def test_reason_shares_a_row_with_the_primary_button(w):
    pg = w.pages["clean"]
    pg.reasonLabel.setText("Nothing to do here"); pg.reasonLabel.setVisible(True); QApplication.processEvents()
    ry = pg.reasonLabel.geometry().center().y(); b = pg.primaryBtn.geometry()
    assert b.top() <= ry <= b.bottom()
    assert pg.reasonLabel.geometry().right() <= b.left()


def test_wrap_check_box_wraps_and_keeps_its_api():
    cb = WrapCheckBox("A very long option label that needs several lines when the room is short")
    cb.setAccessibleName(cb.text())
    wide, narrow = cb.sizeHint(), cb.heightForWidth(150)
    assert narrow > wide.height()
    assert cb.hasHeightForWidth() and cb.accessibleName() == cb.text()
    seen = []
    cb.toggled.connect(seen.append); cb.setChecked(True)
    assert cb.isChecked() and seen == [True]
    cb.resize(150, narrow); cb.show(); QApplication.processEvents()
    assert cb.height() >= narrow


def test_narrow_width_hides_type_and_size_columns(w):
    pg = w.pages["clean"]
    assert not pg.fileTable.isColumnHidden(2) and not pg.fileTable.isColumnHidden(3)
    w.resize(720, 440); QApplication.processEvents()
    assert pg.width() < tokens.NARROW_W
    assert pg.fileTable.isColumnHidden(2) and pg.fileTable.isColumnHidden(3) and pg.resultTable.isColumnHidden(3)
    assert not pg.fileTable.isColumnHidden(1)
    w.resize(960, 640); QApplication.processEvents()
    assert not pg.fileTable.isColumnHidden(2) and not pg.resultTable.isColumnHidden(3)


def test_primary_shortcut_on_disabled_button_says_why(w):
    pg = w.pages["clean"]
    assert not pg.primaryBtn.isEnabled()
    w.set_status("Ready")
    w._press_primary()
    assert w.statusLine.text() and w.statusLine.text() != "Ready"


def test_drag_over_state_property_cue_and_clear(w):
    w.set_tab("clean"); p = w.pages["clean"]
    assert not p.emptyState.property("dropState") and not p.dropCue.isVisible()
    p.set_drop_active(True)
    assert p.emptyState.property("dropState") == "ok" and p.fileTable.property("dropState") == "ok"
    assert "Drop files to add them" in p.emptyState.text()
    p.set_drop_active(False)
    assert not p.emptyState.property("dropState") and not p.fileTable.property("dropState")
    p.view.setCurrentIndex(1)           # a list is showing: the cue label carries the text
    p.set_drop_active(True)
    assert p.dropCue.isVisible() and p.dropCue.text() == "Drop files to add them"
    p.set_drop_active(False)
    assert not p.dropCue.isVisible()


def test_drag_over_refused_while_busy_and_cleared_on_leave_and_drop(w):
    from PySide6.QtCore import QMimeData, QUrl
    from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDropEvent
    from PySide6.QtCore import QPoint, QPointF, Qt
    w.set_tab("clean"); p = w.pages["clean"]
    md = QMimeData(); md.setUrls([QUrl.fromLocalFile(__file__)])
    w.busy = True
    w.dragEnterEvent(QDragEnterEvent(QPoint(5, 5), Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier))
    assert p.emptyState.property("dropState") == "refused" and "Wait for the current run" in p.emptyState.text()
    w.dragLeaveEvent(QDragLeaveEvent())
    assert not p.emptyState.property("dropState")
    w.busy = False
    w.dragEnterEvent(QDragEnterEvent(QPoint(5, 5), Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier))
    assert p.emptyState.property("dropState") == "ok"
    w.dropEvent(QDropEvent(QPointF(5, 5), Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier))
    assert not p.emptyState.property("dropState")


def test_nav_button_drop_target_state(w):
    from PySide6.QtCore import QMimeData, QPoint, Qt, QUrl
    from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent
    b = w.nav["encrypt"]
    md = QMimeData(); md.setUrls([QUrl.fromLocalFile(__file__)])
    b.dragEnterEvent(QDragEnterEvent(QPoint(5, 5), Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier))
    assert b.property("dropTarget") is True
    b.dragLeaveEvent(QDragLeaveEvent())
    assert not b.property("dropTarget")


def test_drag_over_rules_use_tokens_only():
    css = tokens.stylesheet("light")
    assert 'dropState="ok"' in css and 'dropTarget="true"' in css
