"""Small widgets and the theme: screen-reader announcements, drop helpers, navigation buttons, token style.
"""
from __future__ import annotations

import html
import sys
from pathlib import Path

from PySide6.QtCore import QEvent, QItemSelection, QItemSelectionModel, QObject, Qt, QRect, QSize, Signal, QPointF, QRectF, QVariantAnimation
from PySide6.QtGui import (QAction, QBrush, QColor, QIcon, QKeySequence, QPainter, QPainterPath, QPalette, QPen, QPixmap)
from PySide6.QtWidgets import (QApplication, QCheckBox, QFrame, QHBoxLayout, QHeaderView, QLabel as _QLabel, QLineEdit, QMessageBox, QProxyStyle, QPushButton, QRadioButton, QStyle, QStyledItemDelegate, QStyleOptionButton,
                               QStyleOptionFocusRect, QSizePolicy, QTableWidget, QToolButton, QVBoxLayout, QWidget)

from .. import tokens
from .. import ui_model as m
from ..i18n import dyn, tr


class QLabel(_QLabel):
    """A label that never interprets its text as rich text. Text from files, archives and the cleaning helper (names,
    reasons, messages) can contain markup such as <img src="file:///..."> or a network path, which Qt's automatic text format
    would load; every label in the window is this class, so none of them can."""

    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.setTextFormat(Qt.PlainText)


def safe_tip(text: str) -> str:
    """A tool tip for text that may come from a file or the cleaning helper. Qt shows a tip as rich text when it looks like
    markup; this escapes the text and says it is rich text, so what is shown is exactly the text and nothing is loaded."""
    return "<qt>" + html.escape(text, quote=False) + "</qt>"


def _eye_icon(widget: QWidget, crossed: bool) -> QIcon:
    """An eye (crossed out while the password is hidden), drawn in the field's text colour: no image files."""
    pm = QPixmap(32, 32)
    pm.setDevicePixelRatio(2.0)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    col = QColor(widget.palette().color(QPalette.Text))
    p.setPen(QPen(col, 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    lens = QPainterPath()
    lens.moveTo(1.5, 8)
    lens.quadTo(8, 1.0, 14.5, 8)
    lens.quadTo(8, 15.0, 1.5, 8)
    p.drawPath(lens)
    p.drawEllipse(QPointF(8, 8), 2.2, 2.2)
    if crossed:
        p.drawLine(QPointF(2.5, 13.5), QPointF(13.5, 2.5))
    p.end()
    return QIcon(pm)


class Reveal(QObject):
    """The eye button inside one or more password fields. One state for all of them: clicking (or Alt+W in a focused
    field) shows or hides every field's text. Replaces a "Show password" check box beside the field."""
    toggled = Signal(bool)

    def __init__(self, edits):
        super().__init__(edits[0])
        self._edits = list(edits)
        self._on = False
        self._actions: list[QAction] = []
        for e in self._edits:
            a = QAction(e)
            a.setCheckable(True)
            a.setShortcut(QKeySequence("Alt+W"))
            a.setShortcutContext(Qt.WidgetShortcut)
            a.toggled.connect(self.setChecked)
            e.addAction(a, QLineEdit.TrailingPosition)
            self._actions.append(a)
        self._apply()

    def isChecked(self) -> bool:
        return self._on

    def setChecked(self, on: bool) -> None:
        changed = bool(on) != self._on
        self._on = bool(on)
        self._apply()
        if changed:
            self.toggled.emit(self._on)

    def _apply(self) -> None:
        text = tr("Hide password") if self._on else tr("Show password")
        for e, a in zip(self._edits, self._actions):
            e.setEchoMode(QLineEdit.Normal if self._on else QLineEdit.Password)
            a.blockSignals(True)
            a.setChecked(self._on)
            a.blockSignals(False)
            a.setIcon(_eye_icon(e, not self._on))
            a.setText(text)
            a.setToolTip(text + " (Alt+W)")


def _announce(widget: QWidget, text: str) -> None:
    """Tell screen readers about a status change (best effort)."""
    widget.setAccessibleDescription(text)
    try:
        from PySide6.QtGui import QAccessible, QAccessibleAnnouncementEvent
        QAccessible.updateAccessibility(QAccessibleAnnouncementEvent(widget, text))
    except Exception:
        pass


def _urls(mime) -> list[Path]:
    return [Path(u.toLocalFile()) for u in mime.urls() if u.isLocalFile()]


# ------------------------------------------------------------------ small widgets
class _NavIcon(QWidget):
    """A 16 px line icon (no image files): 1.5 px stroke, filled while its page is selected. Unselected it uses the
    secondary text colour; selected the main text colour (the label is bold then, so colour is never the only cue)."""
    STROKE = 1.5

    def __init__(self, tab: str):
        super().__init__()
        self.tab = tab
        self.filled = False
        self.setFixedSize(16, 16)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def set_filled(self, on: bool) -> None:
        if on != self.filled:
            self.filled = on
            self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pal = self.palette()
        col = pal.color(QPalette.Text if self.filled or high_contrast_active() else QPalette.PlaceholderText)
        p.setPen(QPen(col, self.STROKE, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        fill = QBrush(col) if self.filled else Qt.NoBrush
        pt = QPointF
        if self.tab == "check":
            p.setBrush(fill); p.drawEllipse(pt(7, 7), 4.5, 4.5)
            p.drawLine(pt(10.4, 10.4), pt(14, 14))
        elif self.tab == "clean":
            for y, x2 in ((3, 14), (8, 10), (13, 14)):
                p.drawLine(pt(2, y), pt(x2, y))
            if self.filled:
                p.setBrush(fill); p.drawEllipse(pt(13, 8), 1.6, 1.6)
        elif self.tab == "encrypt":
            p.drawArc(5, 1, 6, 8, 0, 180 * 16)
            p.setBrush(fill); p.drawRoundedRect(3, 7, 10, 7, 1, 1)
        elif self.tab == "shred":
            p.drawLine(pt(3, 4), pt(13, 4)); p.drawLine(pt(6, 4), pt(6, 2)); p.drawLine(pt(6, 2), pt(10, 2))
            p.drawLine(pt(10, 2), pt(10, 4))
            if self.filled:
                p.setBrush(fill)
                p.drawPolygon([pt(4.5, 4), pt(5.2, 14), pt(10.8, 14), pt(11.5, 4)])
            else:
                p.drawPolyline([pt(4.5, 4), pt(5.2, 14), pt(10.8, 14), pt(11.5, 4)])
        elif self.tab == "settings":
            p.setBrush(fill)
            for y, x in ((4, 5), (12, 11)):
                p.drawLine(pt(2, y), pt(14, y)); p.drawEllipse(pt(x, y), 2, 2)
        elif self.tab == "about":
            p.setBrush(fill); p.drawEllipse(pt(8, 8), 6, 6)
            if self.filled:
                p.setPen(QPen(pal.color(QPalette.Highlight), self.STROKE, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawLine(pt(8, 7), pt(8, 11.5)); p.drawPoint(pt(8, 4.6))
        p.end()


class LogoMark(QWidget):
    """The Shiva mark (three flat faces on a near-black tile), drawn from its polygons so no image file or SVG module is
    needed. The same colours in both themes: the tile carries its own ground."""

    def __init__(self, size: int = 26):
        super().__init__()
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        k = self.width() / 1024
        p.scale(k, k)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#0A0A0A")); p.drawRoundedRect(QRectF(0, 0, 1024, 1024), 232, 232)
        p.translate(0, 40)
        for pts, col in (([(512, 140), (150, 800), (512, 604)], "#FFFFFF"), ([(512, 140), (874, 800), (512, 604)], "#8A8A8A"),
                         ([(150, 800), (874, 800), (512, 604)], "#3A3A3A")):
            p.setBrush(QColor(col)); p.drawPolygon([QPointF(x, y) for x, y in pts])
        p.setBrush(Qt.NoBrush); p.setPen(QPen(QColor("#0A0A0A"), 22, Qt.SolidLine, Qt.FlatCap, Qt.RoundJoin))
        p.drawPolyline([QPointF(512, 140), QPointF(512, 604), QPointF(150, 800)]); p.drawLine(QPointF(512, 604), QPointF(874, 800))
        p.end()


def logo_icon(sizes=(16, 20, 24, 32, 48, 64, 128, 256)) -> QIcon:
    """The mark as a window icon, one frame per size, drawn by LogoMark (needs a QApplication)."""
    icon = QIcon()
    for n in sizes:
        icon.addPixmap(LogoMark(n).grab())
    return icon


class DimLayer(QWidget):
    """A translucent black layer over a window while a modal dialog is open (so the page behind recedes). It never takes
    focus or mouse input, follows the window size, and is not drawn in Windows High Contrast (the user's colours stay)."""

    def __init__(self, window: QWidget):
        super().__init__(window)
        self._host = window
        self.setObjectName("dimLayer")
        self.setFocusPolicy(Qt.NoFocus)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        window.installEventFilter(self)
        self.setGeometry(window.rect())
        self.raise_(); self.show()

    def eventFilter(self, obj, e) -> bool:
        if obj is self._host and e.type() == QEvent.Resize:
            self.setGeometry(self._host.rect())
        return False

    def remove(self) -> None:
        self._host.removeEventFilter(self)
        self.hide(); self.deleteLater()

    def paintEvent(self, _e) -> None:
        if high_contrast_active():
            return
        theme = tokens.theme_from_palette(self.palette())
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, round(255 * tokens.SCRIM_ALPHA[theme])))
        p.end()


class OptionCard(QFrame):
    """One rounded surface holding option rows; a hairline separates the rows that are shown. Hidden while no row is
    shown. Which options count is decided by ui_model.option_view, never by this container."""

    def __init__(self):
        super().__init__()
        self.setObjectName("optionCard")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(tokens.SPACE[3], tokens.SPACE[2], tokens.SPACE[3], tokens.SPACE[2])
        self._lay.setSpacing(tokens.SPACE[4])        # a hairline sits in the middle of this gap: 8 px above and below

    def add_row(self, w: QWidget) -> None:
        self._lay.addWidget(w)

    def _shown_rows(self) -> list[QWidget]:
        rows = [self._lay.itemAt(i).widget() for i in range(self._lay.count())]
        return [w for w in rows if w is not None and not w.isHidden()]

    def sync(self) -> None:
        self.setVisible(bool(self._shown_rows()))

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        rows = self._shown_rows()
        if len(rows) < 2:
            return
        if high_contrast_active():
            col = self.palette().color(QPalette.Mid)
        else:
            col = QColor(tokens.COLORS[tokens.theme_from_palette(self.palette())]["line"])
        p = QPainter(self)
        p.setPen(QPen(col, 1))
        for w in rows[1:]:
            y = w.geometry().top() - self._lay.spacing() // 2
            p.drawLine(1, y, self.width() - 2, y)
        p.end()


class DisclosureRow(QPushButton):
    """A whole row that shows or hides a group of options: a chevron (right while closed, down while open) and a label.
    The entire row is the click target (also Space with the keyboard). It is a checkable button, so `isChecked()`,
    `setChecked()` and `toggled` work as they do for a check box, and a screen reader announces a toggle button."""

    def __init__(self, text: str = ""):
        super().__init__(text)
        self.setObjectName("disclosure")
        self.setCheckable(True); self.setAutoDefault(False)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._ring = False          # the focus ring shows for keyboard focus only, not after a click

    def focusInEvent(self, e) -> None:
        self._ring = e.reason() != Qt.MouseFocusReason
        super().focusInEvent(e)

    def _label_left(self) -> int:
        st = self.style()
        return st.pixelMetric(QStyle.PM_IndicatorWidth) + st.pixelMetric(QStyle.PM_CheckBoxLabelSpacing)

    def sizeHint(self) -> QSize:
        return QSize(self._label_left() + self.fontMetrics().horizontalAdvance(self.text()) + tokens.SPACE[3],
                     tokens.TARGET["check_h"])

    def minimumSizeHint(self) -> QSize:
        return QSize(self._label_left() + self.fontMetrics().horizontalAdvance("W") * 4, tokens.TARGET["check_h"])

    def paintEvent(self, _e) -> None:
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        pal = self.palette()
        hc = high_contrast_active()
        if hc:
            text = sec = pal.color(QPalette.WindowText); hover = None; focus = pal.color(QPalette.Highlight)
        else:
            c = tokens.COLORS[tokens.theme_from_palette(pal)]
            text, sec, hover, focus = QColor(c["text"]), QColor(c["text-secondary"]), QColor(c["surface-strong"]), QColor(c["accent"])
        r = QRectF(self.rect())
        if hover is not None and self.underMouse():
            p.setPen(Qt.NoPen); p.setBrush(hover); p.drawRoundedRect(r, tokens.RADIUS["control"], tokens.RADIUS["control"])
        p.save()
        p.translate(self.style().pixelMetric(QStyle.PM_IndicatorWidth) / 2, r.height() / 2)
        if self.isChecked():
            p.rotate(90)
        p.setPen(QPen(sec, 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)); p.setBrush(Qt.NoBrush)
        p.drawPolyline([QPointF(-2.5, -4.5), QPointF(2.5, 0), QPointF(-2.5, 4.5)])
        p.restore()
        p.setPen(text)
        left = self._label_left()
        p.drawText(QRectF(left, 0, r.width() - left, r.height()), int(Qt.AlignLeft | Qt.AlignVCenter | Qt.TextSingleLine), self.text())
        if self.hasFocus() and self._ring:
            p.setPen(QPen(focus, tokens.FOCUS["width"])); p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r.adjusted(1, 1, -1, -1), tokens.RADIUS["control"], tokens.RADIUS["control"])
        p.end()


class StatusDelegate(QStyledItemDelegate):
    """Status column: a solid bar (`BAR_W` px, `tape` colour) at the left edge of a row that is skipped or not supported.
    The status word and icon carry the meaning; the bar only repeats it. Not drawn in Windows High Contrast."""
    ROLE = Qt.UserRole + 7

    def paint(self, painter, option, index) -> None:
        super().paint(painter, option, index)
        if index.data(self.ROLE) and not high_contrast_active():
            r = QRectF(option.rect.left(), option.rect.top() + 1, tokens.BAR_W, option.rect.height() - 2)
            painter.fillRect(r, QColor(tokens.COLORS[tokens.theme_from_palette(option.palette)]["tape"]))


class EmptyCard(QFrame):
    """The empty-list drop surface: a card on the flat `sunken` fill that holds a file icon, a heading,
    one sentence, and the "Add files" / "Add folder" buttons side by side. It is the drag target
    (`dropState` property, styled by the token sheet as QFrame#emptyDrop)."""

    def __init__(self):
        super().__init__()
        self.setObjectName("emptyDrop")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self._head, self._sub = "", ""
        outerLay = QVBoxLayout(self)
        outerLay.setContentsMargins(tokens.SPACE[5], tokens.SPACE[5], tokens.SPACE[5], tokens.SPACE[5])
        outerLay.addStretch(1)
        lay = QVBoxLayout()
        lay.setSpacing(tokens.SPACE[1])
        outerLay.addLayout(lay)
        outerLay.addStretch(1)
        self.iconLabel = QLabel(); self.iconLabel.setAlignment(Qt.AlignCenter)
        self.headLabel = QLabel(); self.headLabel.setObjectName("emptyHead"); self.headLabel.setAlignment(Qt.AlignCenter)
        self.headLabel.setWordWrap(True)
        self.subLabel = QLabel(); self.subLabel.setObjectName("emptySub"); self.subLabel.setAlignment(Qt.AlignCenter)
        self.subLabel.setWordWrap(True)
        for w in (self.iconLabel, self.headLabel, self.subLabel):
            lay.addWidget(w)
        self.addBtn = QPushButton(tr("&Add files...")); self.addBtn.setAccessibleName(tr("Add files"))
        self.addBtn.setProperty("primary", True)
        self.folderBtn = QPushButton(tr("Add &folder...")); self.folderBtn.setAccessibleName(tr("Add folder"))
        row = QHBoxLayout(); row.setSpacing(tokens.SPACE[2])
        row.addStretch(1); row.addWidget(self.addBtn); row.addWidget(self.folderBtn); row.addStretch(1)
        lay.addSpacing(tokens.SPACE[3]); lay.addLayout(row)
        for b in (self.addBtn, self.folderBtn):
            b.setMinimumHeight(tokens.TARGET["button_h"])
        self._paint_icon()

    # -- texts: the heading and the sentence (the accessible name is both)
    def set_texts(self, head: str, sub: str) -> None:
        self._head, self._sub = head, sub
        self.headLabel.setText(head); self.subLabel.setText(sub); self.subLabel.setVisible(bool(sub))
        self.setAccessibleName(f"{head}. {sub}" if sub else head)

    def text(self) -> str:
        return f"{self._head}\n{self._sub}" if self._sub else self._head

    def _paint_icon(self) -> None:
        size, scale = 40, 2
        pix = QPixmap(size * scale, size * scale); pix.fill(Qt.transparent); pix.setDevicePixelRatio(scale)
        p = QPainter(pix); p.setRenderHint(QPainter.Antialiasing)
        hc = high_contrast_active()
        p.setPen(QPen(self.palette().color(QPalette.Text if hc else QPalette.PlaceholderText), 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        pt = QPointF
        # a down arrow onto a line (a 24-unit drawing scaled to 40): "drop it here"
        p.drawLine(pt(20, 7), pt(20, 25))
        p.drawPolyline([pt(11.7, 18.3), pt(20, 26.7), pt(28.3, 18.3)])
        p.drawLine(pt(8.3, 33.3), pt(31.7, 33.3))
        p.end()
        self.iconLabel.setPixmap(pix)

    def changeEvent(self, e) -> None:
        if e.type() in (QEvent.PaletteChange, QEvent.StyleChange) and hasattr(self, "iconLabel"):
            self._paint_icon()
        super().changeEvent(e)


class NavButton(QToolButton):
    """Checkable sidebar item: a drawn icon and the title; the scope line is the tooltip and part of the accessible
    name. Accepts file drops."""
    dropped = Signal(list)

    def __init__(self, tab: str):
        super().__init__()
        title, sub = m.TITLES[tab]
        self.tab = tab
        self.setObjectName("nav"); self.setCheckable(True); self.setAutoExclusive(True)
        self.setFocusPolicy(Qt.NoFocus)    # TabFocus while checked: the sidebar is one tab stop, on the selected item
        self.toggled.connect(self._roving)
        self.setAccessibleName(f"{dyn(title)}, {dyn(sub)}" if sub else dyn(title))
        self.setToolTip(dyn(sub))
        self.setFixedHeight(tokens.TARGET["nav_h"])
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAcceptDrops(True)
        lay = QHBoxLayout(self); lay.setContentsMargins(tokens.SPACE[3], 0, tokens.SPACE[3], 0); lay.setSpacing(tokens.SPACE[3])
        icon = self.icon_widget = _NavIcon(tab)
        a = self.label = QLabel(dyn(title))
        self._title, self._sub = dyn(title), dyn(sub)
        for w in (icon, a):
            w.setAttribute(Qt.WA_TransparentForMouseEvents)
        lay.addWidget(icon); lay.addWidget(a, 1)

    def set_compact(self, on: bool) -> None:
        """Icon only (narrow window): the name stays as the accessible name and shows as the tooltip."""
        self.label.setVisible(not on)
        self.setToolTip("\n".join(x for x in (self._title, self._sub) if x) if on else self._sub)
        lay = self.layout(); m = tokens.SPACE[3] if not on else (tokens.SIDEBAR_ICON_W - 16) // 2 - tokens.SPACE[2] - 1
        lay.setContentsMargins(m, 0, m, 0)

    def _roving(self, on: bool) -> None:
        """Only the selected item takes Tab (focus ring only for keyboard users); the arrow keys still move between the
        items and select them. The description says which item is the current page."""
        self.setFocusPolicy(Qt.TabFocus if on else Qt.NoFocus)
        self.icon_widget.set_filled(on)
        self.setAccessibleDescription(tr("Current page") if on else "")

    def _set_target(self, on: bool) -> None:
        if bool(self.property("dropTarget")) == on:
            return
        self.setProperty("dropTarget", on)
        if high_contrast_active():
            self.setStyleSheet("QToolButton#nav { border: 2px dashed palette(highlight); }" if on else "")
        self.style().unpolish(self); self.style().polish(self); self.update()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            self._set_target(True)
            e.acceptProposedAction()

    dragMoveEvent = dragEnterEvent

    def dragLeaveEvent(self, e):
        self._set_target(False)

    def dropEvent(self, e):
        self._set_target(False)
        self.dropped.emit(_urls(e.mimeData()))
        e.acceptProposedAction()


class WrapCheckBox(QCheckBox):
    """A check box whose label wraps onto several lines when the width is short (a plain QCheckBox clips it).
    The text, accessible name and signals are those of QCheckBox."""
    _FLAGS = Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        pol = QSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        pol.setHeightForWidth(True)
        self.setSizePolicy(pol)

    def setText(self, text: str) -> None:
        super().setText(text)
        self.updateGeometry()

    def setDescription(self, text: str) -> None:
        """A second line in secondary text under the label: what the option does or costs. Also the accessible description."""
        self._desc = text
        self.setAccessibleDescription(text)
        self.updateGeometry(); self.update()

    _desc = ""
    _DESC_GAP, _DESC_BOTTOM = 2, 6

    def _label_left(self) -> int:
        st = self.style()
        return st.pixelMetric(QStyle.PM_IndicatorWidth) + st.pixelMetric(QStyle.PM_CheckBoxLabelSpacing)

    def _line_h(self, text: str, w: int) -> int:
        return self.fontMetrics().boundingRect(QRect(0, 0, max(1, w), 10000), int(self._FLAGS), text).height()

    def _text_top(self) -> int:
        """Top of the first text line: the line is centred in a one-row box, the same centre line as the indicator."""
        return max(0, (tokens.TARGET["check_h"] - self.fontMetrics().height()) // 2 - 1)   # 1 px up: Latin and CJK ink centres differ

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, w: int) -> int:
        avail = w - self._label_left()
        h = self._line_h(self.text(), avail)
        if self._desc:
            return max(tokens.TARGET["check_h"], self._text_top() + h + self._DESC_GAP + self._line_h(self._desc, avail)
                       + self._DESC_BOTTOM)
        return max(tokens.TARGET["check_h"], h + 2 * self._text_top())

    def sizeHint(self) -> QSize:
        fm = self.fontMetrics()
        w = self._label_left() + max(fm.horizontalAdvance(self.text()), fm.horizontalAdvance(self._desc))
        return QSize(w, self.heightForWidth(w))

    def minimumSizeHint(self) -> QSize:
        return QSize(self._label_left() + self.fontMetrics().horizontalAdvance("W") * 8, tokens.TARGET["check_h"])

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        opt = QStyleOptionButton(); self.initStyleOption(opt)
        st = self.style()
        text = opt.text
        opt.text = ""
        ind = st.subElementRect(QStyle.SE_CheckBoxIndicator, opt, self)
        ind.moveTop((tokens.TARGET["check_h"] - ind.height()) // 2)       # beside the first line, also when the label wraps
        opt.rect = ind
        st.drawPrimitive(QStyle.PE_IndicatorCheckBox, opt, p, self)
        left = self._label_left()
        top = self._text_top()
        trect = QRect(left, top, self.width() - left, self.height() - top)
        st.drawItemText(p, trect, int(self._FLAGS), opt.palette, bool(opt.state & QStyle.State_Enabled), text, QPalette.WindowText)
        if self._desc:
            drect = QRect(left, top + self._line_h(text, self.width() - left) + self._DESC_GAP, self.width() - left, self.height())
            st.drawItemText(p, drect, int(self._FLAGS), opt.palette, bool(opt.state & QStyle.State_Enabled), self._desc,
                            QPalette.Text if high_contrast_active() else QPalette.PlaceholderText)
        if self.hasFocus():
            f = QStyleOptionFocusRect(); f.initFrom(self); f.rect = trect
            st.drawPrimitive(QStyle.PE_FrameFocusRect, f, p, self)
        p.end()


class _Table(QTableWidget):
    deleteRequested = Signal()
    copyRequested = Signal()

    def __init__(self, *args):
        super().__init__(*args)
        self.setTabKeyNavigation(False)    # Tab leaves the table (the default walks cell by cell and never lets go)

    _HINT_ROWS = 5      # the table asks for this many rows at most; it grows into spare height up to its content

    def contentHeight(self) -> int:
        return self.horizontalHeader().height() + sum(self.rowHeight(i) for i in range(self.rowCount())) + 2 * self.frameWidth()

    def sizeHint(self):
        n = min(self.rowCount(), self._HINT_ROWS)
        h = self.horizontalHeader().height() + sum(self.rowHeight(i) for i in range(n)) + 2 * self.frameWidth()
        return QSize(super().sizeHint().width(), max(h, 100))

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Delete:
            self.deleteRequested.emit()
        elif e.matches(QKeySequence.Copy):
            self.copyRequested.emit()
        else:
            super().keyPressEvent(e)


class SelectAllHeader(QHeaderView):
    """Horizontal header with a select-all box at the left of the first section. The box mirrors the table's row
    selection: off (no row), dash (some), on (every row that can be chosen). A click selects those rows, or clears the
    selection when all are already selected. Rows whose first cell carries `skip_role` (not supported) are left out,
    as Ctrl+A in the table still selects every row. Keyboard users have Ctrl+A and the row selection itself."""
    BOX = 16
    PAD = 34            # room for the box before the section label (matches the style sheet padding of section:first)

    def __init__(self, table: QTableWidget, skip_role):
        super().__init__(Qt.Horizontal, table)
        self._table, self._skip = table, skip_role
        self.setObjectName("selectAllHeader")
        # its own rule, not the token sheet: in Windows High Contrast no token sheet is applied and the box would cover
        # the label
        self.setStyleSheet(f"QHeaderView#selectAllHeader::section:first {{ padding-left: {self.PAD}px; }}")

    def connect_selection(self) -> None:
        """Call after the table has its model and header: repaint the box whenever the selection or the rows change."""
        self._table.selectionModel().selectionChanged.connect(lambda *_: self.viewport().update())
        self._table.model().rowsInserted.connect(lambda *_: self.viewport().update())
        self._table.model().rowsRemoved.connect(lambda *_: self.viewport().update())
        self._table.model().dataChanged.connect(lambda *_: self.viewport().update())   # a row can turn "not supported"

    def _choosable(self) -> list[int]:
        t = self._table
        return [i for i in range(t.rowCount()) if not (t.item(i, 0) and t.item(i, 0).data(self._skip))]

    def state(self) -> Qt.CheckState:
        rows = self._choosable()
        chosen = {i.row() for i in self._table.selectionModel().selectedRows()} if self._table.selectionModel() else set()
        n = sum(1 for i in rows if i in chosen)
        if not rows or n == 0:
            return Qt.Unchecked
        return Qt.Checked if n == len(rows) else Qt.PartiallyChecked

    def box_rect(self) -> QRect:
        x = self.sectionViewportPosition(0) + (self.PAD - self.BOX) // 2
        return QRect(x, (self.height() - self.BOX) // 2, self.BOX, self.BOX)

    def paintSection(self, painter, rect, index) -> None:
        super().paintSection(painter, rect, index)
        if index != 0:
            return
        st = self.state()
        opt = QStyleOptionButton()
        opt.rect = self.box_rect()
        opt.state = QStyle.State_Enabled if self._table.isEnabled() and self._choosable() else QStyle.State_None
        opt.state |= {Qt.Checked: QStyle.State_On, Qt.PartiallyChecked: QStyle.State_NoChange}.get(st, QStyle.State_Off)
        painter.save()
        self.style().drawPrimitive(QStyle.PE_IndicatorCheckBox, opt, painter, None)
        painter.restore()

    def toggle(self) -> None:
        t = self._table
        rows = self._choosable()
        if not rows or not t.isEnabled():
            return
        sm = t.selectionModel()
        if self.state() == Qt.Checked:
            t.clearSelection()
        else:
            sel = QItemSelection()
            for i in rows:
                sel.select(t.model().index(i, 0), t.model().index(i, t.columnCount() - 1))
            sm.select(sel, QItemSelectionModel.ClearAndSelect)
        self.viewport().update()

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton and self.box_rect().adjusted(-4, -4, 4, 4).contains(e.position().toPoint()):
            self._pressed_box = True
            e.accept()
            return
        self._pressed_box = False
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        if getattr(self, "_pressed_box", False):
            self._pressed_box = False
            if self.box_rect().adjusted(-4, -4, 4, 4).contains(e.position().toPoint()):
                self.toggle()
            e.accept()
            return
        super().mouseReleaseEvent(e)


class _HoverGlow(QWidget):
    """Hover effect of a push button: a soft radial glow in the button's text colour grows from the centre while the
    pointer is over the button and shrinks when it leaves (500 ms). A child drawn over the button that ignores the mouse,
    created on the first hover by `_GlowHub` (never inside the style's polish, which also runs while widgets are being
    set up or torn down). Not on links, segments, disabled buttons or in Windows High Contrast; with the animation
    effects off it jumps."""
    MS = 500
    SCALE = 4.0         # the glow grows to 4x the button's half diagonal; transparent from 70 % of its radius

    def __init__(self, button: QPushButton):
        super().__init__(button)

        self.progress = 0.0
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.NoFocus)
        self._anim = QVariantAnimation(self)
        self._anim.valueChanged.connect(self._step)
        self.resize(button.size())

    @staticmethod
    def applies(b: QPushButton) -> bool:
        return b.objectName() != "learnLink" and not b.property("segment")

    def _step(self, v) -> None:
        self.progress = float(v)
        self.update()

    def _go(self, target: float) -> None:
        self._anim.stop()
        if not animations_enabled() or not self.parentWidget().isVisible():
            self._step(target)
            return
        self._anim.setStartValue(self.progress); self._anim.setEndValue(target)
        self._anim.setDuration(max(1, int(self.MS * abs(target - self.progress))))
        self._anim.start()

    def paintEvent(self, _e) -> None:
        if self.progress <= 0 or not self.parentWidget().isEnabled() or not self.applies(self.parentWidget()) or high_contrast_active():
            return
        from PySide6.QtGui import QRadialGradient
        r = QRectF(self.rect())
        radius = self.SCALE * self.progress * ((r.width() ** 2 + r.height() ** 2) ** 0.5) / 2
        if radius < 1:
            return
        col = QColor(self.parentWidget().palette().color(QPalette.ButtonText))
        g = QRadialGradient(r.center(), radius)
        inner = QColor(col); inner.setAlphaF(0.25)
        outer = QColor(col); outer.setAlphaF(0.0)
        g.setColorAt(0.0, inner); g.setColorAt(0.7, outer); g.setColorAt(1.0, outer)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath(); path.addRoundedRect(r.adjusted(1, 1, -1, -1), tokens.RADIUS["control"], tokens.RADIUS["control"])
        p.setClipPath(path)
        p.fillRect(r, QBrush(g))
        p.end()


class _GlowHub(QObject):
    """One event filter for every push button: makes the button's `_HoverGlow` on its first hover and drives it."""

    def eventFilter(self, obj, e) -> bool:
        t = e.type()
        if not isinstance(obj, QPushButton) or t not in (QEvent.Enter, QEvent.Leave, QEvent.Hide, QEvent.Resize, QEvent.EnabledChange):
            return False
        g = glow_of(obj)
        if t == QEvent.Enter and obj.isEnabled() and _HoverGlow.applies(obj):
            if g is None:
                g = _HoverGlow(obj)
                g.show()
            g.resize(obj.size()); g.raise_(); g._go(1.0)
        elif g is None:
            return False
        elif t == QEvent.Resize:
            g.resize(obj.size())
        elif t in (QEvent.Leave, QEvent.Hide) or (t == QEvent.EnabledChange and not obj.isEnabled()):
            g._go(0.0)
        return False


GLOW_HUB = _GlowHub()


def glow_of(b: QPushButton):
    """The button's hover glow, or None before its first hover (looked up, not stored, so no Python reference ties the
    two wrappers together)."""
    return b.findChild(_HoverGlow, options=Qt.FindDirectChildrenOnly)


class _CheckAnim(QObject):
    """Animates a check box between unchecked (0) and checked (1): the box opens a gap and the mark is drawn in, 150 ms.
    The style reads `progress`; with the Windows animation effects off, or while the box is hidden, it jumps."""
    MS = 150

    def __init__(self, box: QCheckBox):
        super().__init__(box)
        self.box = box
        self.progress = 1.0 if box.isChecked() else 0.0
        self._anim = QVariantAnimation(self, duration=self.MS)
        self._anim.valueChanged.connect(self._step)
        box.toggled.connect(self._toggled)

    def _step(self, v) -> None:
        self.progress = float(v)
        self.box.update()

    def _toggled(self, on: bool) -> None:
        target = 1.0 if on else 0.0
        self._anim.stop()
        if not self.box.isVisible() or not animations_enabled():
            self._step(target)
            return
        self._anim.setStartValue(self.progress); self._anim.setEndValue(target)
        self._anim.setDuration(int(self.MS * abs(target - self.progress)))
        self._anim.start()


class _TokenStyle(QProxyStyle):
    """Fusion with check boxes and radio buttons drawn in the token colours (border, accent fill, check mark)."""

    def __init__(self, theme: str):
        super().__init__("Fusion")
        self._c = tokens.COLORS[theme]

    def polish(self, arg):
        super().polish(arg)
        if isinstance(arg, (QPushButton, QRadioButton)) and not getattr(arg, "_focus_visible_hooked", False):
            arg._focus_visible_hooked = True
            arg.installEventFilter(FOCUS_VISIBLE)      # only the buttons are watched, not every event of the application
        if isinstance(arg, QPushButton) and not getattr(arg, "_glow_hooked", False):
            arg._glow_hooked = True
            arg.installEventFilter(GLOW_HUB)
        if isinstance(arg, QCheckBox) and not hasattr(arg, "_check_anim"):
            arg._check_anim = _CheckAnim(arg)

    def drawPrimitive(self, element, option, painter, widget=None):
        if element == QStyle.PE_FrameFocusRect and widget is not None and widget.property("segment"):
            return      # a segment draws its own focus border (style sheet, kbFocus)
        if element == QStyle.PE_FrameFocusRect and not isinstance(widget, (QPushButton, QToolButton)):
            # check boxes, radios, table cells: the buttons' ring (accent, focus width); shown for keyboard focus only
            if option.state & QStyle.State_KeyboardFocusChange:
                painter.save()
                painter.setRenderHint(QPainter.Antialiasing)
                painter.setPen(QPen(QColor(self._c["accent"]), tokens.FOCUS["width"]))
                painter.setBrush(Qt.NoBrush)
                painter.drawRoundedRect(QRectF(option.rect).adjusted(1, 1, -1, -1), 3, 3)
                painter.restore()
            return
        if element == QStyle.PE_IndicatorRadioButton and widget is not None and widget.property("segment"):
            return      # a segment has no indicator
        if element not in (QStyle.PE_IndicatorCheckBox, QStyle.PE_IndicatorRadioButton):
            return super().drawPrimitive(element, option, painter, widget)
        c = self._c
        on = bool(option.state & QStyle.State_On)
        enabled = bool(option.state & QStyle.State_Enabled)
        radio = element == QStyle.PE_IndicatorRadioButton
        if not radio:
            self._draw_check_box(painter, option, on, enabled, widget, partial=bool(option.state & QStyle.State_NoChange))
            return
        r = QRectF(option.rect).adjusted(1.5, 1.5, -1.5, -1.5)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        border = QColor(c["primary"] if on and enabled else c["border"] if enabled else c["line"])
        painter.setPen(QPen(border, 1.5))
        painter.setBrush(QColor(c["primary"] if on and enabled else c["sunken"] if enabled else c["surface-strong"]))
        painter.drawEllipse(r)
        if on:
            painter.setPen(Qt.NoPen); painter.setBrush(QColor(c["on-primary"] if enabled else c["disabled-text"]))
            painter.drawEllipse(r.center(), r.width() / 6, r.width() / 6)
        painter.restore()

    def _draw_check_box(self, painter, option, on: bool, enabled: bool, widget=None, partial: bool = False) -> None:
        """An outlined rounded square and a bold check mark that leaves the top-right corner, drawn on a 24 x 24 grid.
        While the box changes state the gap in the outline opens and the mark is drawn in (dash lengths of the 24-unit
        outline: 88 solid -> 80 on / 18 off; the mark: 0 -> its full length); an unchecked box is dimmed. `partial`
        (some but not all rows chosen) draws the full-strength closed outline with a short dash and no mark."""
        c = self._c
        anim = getattr(widget, "_check_anim", None)
        t = anim.progress if anim else (1.0 if on else 0.0)
        if partial:
            base = QColor(c["primary"] if enabled else c["disabled-text"])
            r = QRectF(option.rect)
            side = min(r.width(), r.height())
            painter.save()
            painter.setRenderHint(QPainter.Antialiasing)
            painter.translate(r.center().x() - side / 2, r.center().y() - side / 2)
            painter.scale(side / 24, side / 24)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(base, 3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawRoundedRect(QRectF(1.5, 1.5, 21, 21), 5, 5)
            painter.setPen(QPen(base, 4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawLine(QPointF(7.5, 12), QPointF(16.5, 12))
            painter.restore()
            return
        base = QColor(c["border"] if enabled else c["disabled-text"])
        if enabled:
            top = QColor(c["primary"])
            base = QColor(round(base.red() + (top.red() - base.red()) * t), round(base.green() + (top.green() - base.green()) * t),
                          round(base.blue() + (top.blue() - base.blue()) * t))
            base.setAlphaF(0.7 + 0.3 * t if t < 1 or not on else 1.0)
            if t == 0 and option.state & QStyle.State_MouseOver:
                base.setAlphaF(0.85)
        r = QRectF(option.rect)
        side = min(r.width(), r.height())
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.translate(r.center().x() - side / 2, r.center().y() - side / 2)
        painter.scale(side / 24, side / 24)
        painter.setBrush(Qt.NoBrush)
        box = QPainterPath()
        box.moveTo(6.5, 1.5); box.lineTo(17.5, 1.5); box.arcTo(12.5, 1.5, 10, 10, 90, -90)
        box.lineTo(22.5, 17.5); box.arcTo(12.5, 12.5, 10, 10, 0, -90)
        box.lineTo(6.5, 22.5); box.arcTo(1.5, 12.5, 10, 10, -90, -90)
        box.lineTo(1.5, 6.5); box.arcTo(1.5, 1.5, 10, 10, 180, -90)
        box.closeSubpath()
        pen = QPen(base, 3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        k = min(1.0, t / 0.667)                       # the outline takes 100 ms of the 150 ms
        if k > 0:
            pen.setDashPattern([(88 - 8 * k) / 3, 18 * k / 3]); pen.setDashOffset(73 / 3)
        painter.setPen(pen)
        painter.drawPath(box)
        shown = 30 * t - 1                            # length of the mark drawn so far (grid units)
        if shown > 0:
            pts = [QPointF(7, 10), QPointF(12, 16), QPointF(22, 2)]
            mark = QPainterPath(pts[0])
            left = shown
            for a, b in zip(pts, pts[1:]):
                seg = ((b.x() - a.x()) ** 2 + (b.y() - a.y()) ** 2) ** 0.5
                f = min(1.0, left / seg)
                mark.lineTo(a + (b - a) * f)
                left -= seg
                if left <= 0:
                    break
            painter.setPen(QPen(base, 4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPath(mark)
        painter.restore()


_HC_LINK_CSS = ("QPushButton#learnLink { text-decoration: underline; border: 2px solid transparent; text-align: left; "
                "background: transparent; padding: 0 4px; } QPushButton#learnLink:focus { border: 2px solid palette(highlight); }")


def link_button(b: QPushButton, indent: bool = False) -> QPushButton:
    """Style a flat button as a link: the token sheet styles #learnLink; in Windows High Contrast (no token sheet) the
    system palette is used instead."""
    b.setObjectName("learnLink"); b.setFlat(True); b.setAutoDefault(False)
    b.setCursor(Qt.PointingHandCursor)
    if indent:
        b.setProperty("indent", True)
    if high_contrast_active():
        b.setStyleSheet(_HC_LINK_CSS + ("QPushButton#learnLink { padding-left: 24px; }" if indent else ""))
    return b


def high_contrast_active() -> bool:
    """True when Windows High Contrast is on (the user's own colours must then be left alone)."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        class HIGHCONTRASTW(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwFlags", ctypes.c_uint), ("lpszDefaultScheme", ctypes.c_void_p)]
        hc = HIGHCONTRASTW(ctypes.sizeof(HIGHCONTRASTW), 0, None)
        ok = ctypes.windll.user32.SystemParametersInfoW(0x0042, hc.cbSize, ctypes.byref(hc), 0)   # SPI_GETHIGHCONTRAST
        return bool(ok and hc.dwFlags & 1)                                                       # HCF_HIGHCONTRASTON
    except Exception:
        return False


def animations_enabled() -> bool:
    """The Windows "Animation effects" setting (client area animation); True where it cannot be read."""
    if sys.platform != "win32":
        return True
    try:
        import ctypes
        on = ctypes.c_int(1)
        ok = ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)   # SPI_GETCLIENTAREAANIMATION
        return bool(on.value) if ok else True
    except Exception:
        return True


class _FocusVisible(QObject):
    """A push button draws its focus ring when the keyboard moved the focus (Tab, Shift+Tab, a shortcut), or when the focus
    arrived by itself (a window opened, a window was re-activated) while the last input was the keyboard. After a mouse
    click, or a window opened by a click, there is no ring: a filled default button then keeps the size of its neighbours."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.keyboard = True        # nothing was pressed yet: show the ring on the first focused button

    def eventFilter(self, obj, ev) -> bool:
        t = ev.type()
        if t == QEvent.KeyPress:
            self.keyboard = True
        elif t in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick):
            self.keyboard = False
        if isinstance(obj, (QPushButton, QRadioButton)) and t in (QEvent.FocusIn, QEvent.FocusOut):
            r = ev.reason()
            kb = t == QEvent.FocusIn and (r in (Qt.TabFocusReason, Qt.BacktabFocusReason, Qt.ShortcutFocusReason)
                                          or (self.keyboard and r in (Qt.ActiveWindowFocusReason, Qt.PopupFocusReason,
                                                                      Qt.OtherFocusReason)))
            if bool(obj.property("kbFocus")) != kb:
                obj.setProperty("kbFocus", kb)
                obj.style().unpolish(obj); obj.style().polish(obj); obj.update()
        return False


FOCUS_VISIBLE = _FocusVisible()


def apply_theme(app: QApplication) -> str:
    """Fusion style, token palette and token style sheet for the system's light or dark theme. Returns the theme,
    or "contrast" (nothing applied: the system colours stay) when Windows High Contrast is on."""
    if high_contrast_active():
        return "contrast"
    theme = tokens.theme_from_palette(app.palette())
    app.setStyle(_TokenStyle(theme))
    pal = QPalette(app.palette())
    for role, hex_color in tokens.palette_roles(theme).items():
        pal.setColor(getattr(QPalette.ColorRole, role), QColor(hex_color))
    off = QColor(tokens.COLORS[theme]["disabled-text"])
    for role in (QPalette.Text, QPalette.ButtonText, QPalette.WindowText):
        pal.setColor(QPalette.Disabled, role, off)
    app.setPalette(pal)
    app.setStyleSheet(tokens.stylesheet(theme))
    font = app.font(); font.setFamilies([f.strip().strip('"') for f in tokens.FONT_FAMILY.split(",") if "sans-serif" not in f]); app.setFont(font)
    return theme


_KIND_ROLE = {"ok": "success", "warning": "warning", "error": "error", "working": "accent",
              "skipped": "text-secondary", "cancelled": "text-secondary", "pending": "text-secondary",
              "ready": "text-secondary"}


def _draw_status(p: QPainter, kind: str, s: float, color: QColor) -> None:
    pen = QPen(color, max(1.5, s / 9), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen); p.setBrush(Qt.NoBrush)
    r = QRectF(s * .09, s * .09, s * .82, s * .82)

    def pt(x, y):
        return QPointF(s * x, s * y)

    if kind == "warning":                                   # triangle with a bar and a dot
        p.drawPolygon([pt(.5, .08), pt(.94, .90), pt(.06, .90)])
        p.drawLine(pt(.5, .38), pt(.5, .62)); p.drawPoint(pt(.5, .76))
        return
    if kind == "ready":                                     # a small dot: an empty circle would look like an unticked radio button
        p.setPen(Qt.NoPen); p.setBrush(color); p.drawEllipse(QPointF(s * .5, s * .5), s * .11, s * .11)
        return
    p.drawEllipse(r)
    if kind == "ok":                                        # check in a circle
        p.drawPolyline([pt(.28, .52), pt(.44, .67), pt(.72, .35)])
    elif kind == "error":                                   # cross in a circle
        p.drawLine(pt(.34, .34), pt(.66, .66)); p.drawLine(pt(.66, .34), pt(.34, .66))
    elif kind == "skipped":                                 # dash in a circle
        p.drawLine(pt(.30, .5), pt(.70, .5))
    elif kind == "cancelled":                               # slash in a circle
        p.drawLine(pt(.30, .70), pt(.70, .30))
    elif kind == "working":                                 # half-filled circle
        p.setBrush(color); p.drawPie(r, 90 * 16, -180 * 16)
    elif kind == "pending":                                 # clock hands
        p.drawPolyline([pt(.5, .28), pt(.5, .5), pt(.66, .6)])


def status_icon(kind: str, size: int = 16, theme: str = "light", high_contrast: bool | None = None,
                palette: QPalette | None = None) -> QIcon:
    """An icon whose SHAPE tells the kind (ok, warning, error, skipped, cancelled, working, pending, ready), so colour is
    never the only cue. Normal colours come from the tokens (success, warning, error ...); the Selected mode uses the
    selected-row text colour. In Windows High Contrast the system palette (Text / HighlightedText) is used instead."""
    hc = high_contrast_active() if high_contrast is None else high_contrast
    pal = palette or QApplication.palette()
    c = tokens.COLORS[theme]
    normal = pal.color(QPalette.Text) if hc else QColor(c[_KIND_ROLE.get(kind, "text-secondary")])
    selected = pal.color(QPalette.HighlightedText) if hc else QColor(c["text"])
    icon = QIcon()
    for mode, color in ((QIcon.Normal, normal), (QIcon.Selected, selected)):
        scale = 2
        pix = QPixmap(size * scale, size * scale); pix.fill(Qt.transparent); pix.setDevicePixelRatio(scale)
        p = QPainter(pix); p.setRenderHint(QPainter.Antialiasing)
        _draw_status(p, kind, size, color)
        p.end()
        icon.addPixmap(pix, mode)
    return icon


def button_icon(kind: str, size: int = 16, theme: str = "light", role: str = "on-error", high_contrast: bool | None = None,
                palette: QPalette | None = None) -> QIcon:
    """A status shape for the inside of a filled button, drawn in the text colour the style sheet gives that button
    (`role`, on-error for the red one; at least 3:1 on its fill, see tests/test_tokens.py) and in the disabled text
    colour while the button is disabled. In Windows High Contrast the system button text colour is used."""
    hc = high_contrast_active() if high_contrast is None else high_contrast
    pal = palette or QApplication.palette()
    c = tokens.COLORS[theme]
    on = pal.color(QPalette.ButtonText) if hc else QColor(c[role])
    off = pal.color(QPalette.Disabled, QPalette.ButtonText) if hc else QColor(c["disabled-text"])
    icon = QIcon()
    for mode, color in ((QIcon.Normal, on), (QIcon.Disabled, off)):
        scale = 2
        pix = QPixmap(size * scale, size * scale); pix.fill(Qt.transparent); pix.setDevicePixelRatio(scale)
        p = QPainter(pix); p.setRenderHint(QPainter.Antialiasing)
        _draw_status(p, kind, size, color)
        p.end()
        icon.addPixmap(pix, mode)
    return icon


def status_item(item, status: str, theme: str) -> None:
    """Put the status icon beside the status word of a table item (the word stays the text and the accessible name)."""
    kind = m.STATUS_KIND.get(status)
    if kind:
        item.setIcon(status_icon(kind, 16, theme))
    item.setData(StatusDelegate.ROLE, status in ("Not supported", "Skipped"))


class PercentBar(QWidget):
    """A thin progress bar with a small pill at the filled edge that shows the percent. `bar` is the QProgressBar,
    `pct` the pill. The pill is hidden in busy mode (range 0..0) because there is no percent to show."""
    PILL_H = 20

    def __init__(self, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QProgressBar
        self.bar = QProgressBar(self); self.bar.setTextVisible(False)
        self.pct = QLabel("", self); self.pct.setObjectName("progressPct")
        self.pct.setAlignment(Qt.AlignmentFlag.AlignCenter); self.pct.setVisible(False)
        self.setFixedHeight(self.PILL_H + 2)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_progress(self, done: int, total: int) -> None:
        self.bar.setValue(done)
        self.pct.setText(f"{done * 100 // total}%" if total else "")
        self.pct.setVisible(total > 0)
        self._place()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e); self._place()

    def _place(self) -> None:
        w, h = self.width(), self.height()
        bh = self.bar.maximumHeight() if self.bar.maximumHeight() < 100 else tokens.BAR_W
        self.bar.setGeometry(0, (h - bh) // 2, w, bh)
        self.pct.setFixedSize(max(self.pct.sizeHint().width(), 40), self.PILL_H)
        rng = self.bar.maximum() - self.bar.minimum()
        frac = (self.bar.value() - self.bar.minimum()) / rng if rng else 0.0
        x = int(w * frac) - self.pct.width() // 2
        self.pct.move(min(max(0, x), w - self.pct.width()), (h - self.PILL_H) // 2)


class IsolationQuestion(QWidget):
    """Shown when Windows can't isolate the file reader: the Warning and a box that is off until the user ticks it."""

    def __init__(self, box_text: str):
        super().__init__()
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0)
        self.warning = QLabel("⚠ " + dyn(m.ISOLATION_WARNING)); self.warning.setObjectName("warningNote"); self.warning.setWordWrap(True)
        self.more = link_button(QPushButton(tr("Learn more"))); self.more.setAccessibleName(tr("Learn more"))
        self.more.clicked.connect(lambda _on=False: QMessageBox.information(self, tr("Isolation"), "\n\n".join(dyn(x) for x in m.ISOLATION_HELP)))
        self.box = WrapCheckBox(dyn(box_text)); self.box.setAccessibleName(self.box.text())
        self.box.setAccessibleDescription(dyn(m.ISOLATION_WARNING))
        lay.addWidget(self.warning); lay.addWidget(self.more, 0, Qt.AlignLeft); lay.addWidget(self.box)

    def ask(self) -> None:
        """Every question starts with the box off."""
        self.box.setChecked(False)
        _announce(self.warning, self.warning.text())
        self.box.setFocus()
