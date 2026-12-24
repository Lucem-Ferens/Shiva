"""The Check page: one PDF, text file or pasted text, what programs read there and people do not see, and a copy without it.

Plain text is decoded and compared here, on a thread. The window never opens a PDF. Helpers answer with lists and plain pixels (metadata/runner.py); what the answers mean in
words is decided in check_model.py. Helpers run on threads of this page; an answer counts only while its job is the current one."""
from __future__ import annotations

import concurrent.futures
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QPointF, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QImage, QKeySequence, QPainter, QPalette, QPen, QShortcut, QTextCursor
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QFileDialog, QFrame, QHBoxLayout, QPlainTextEdit, QPushButton,
                               QScrollArea, QSizePolicy, QStackedWidget, QTextBrowser, QTextEdit, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import check_model as c
from .. import errors, i18n, output, tokens
from .. import text_model as x
from .. import ui_model as m
from ..i18n import dyn, tr, trf
from ..metadata import CleanCancelled, CleanError, runner, text_hidden
from .clipboard import copy_text, kept_out
from .widgets import EmptyCard, IsolationQuestion, PercentBar, QLabel, WrapCheckBox, _announce, high_contrast_active, link_button, safe_tip

if TYPE_CHECKING:
    from .window import MainWindow

ROW_ROLE, NUMBER_ROLE = Qt.UserRole, Qt.UserRole + 1     # the row or the page of a group; the number of a finding
KEEP_PICTURES = 3
STRIP, DIALOG = 1000, 50_000        # characters of a finding that are shown; Qt lays out a longer line for minutes
NOT_COPIED = "The text couldn't be copied: another program may be using the clipboard. Try again."
BUSY_TEXT = "Wait for the current run to finish."


class TooLarge(CleanError):
    """The file is over the limit; it was not read."""


class NotAPdf(CleanError):
    """The reader could not open the file, and it does not carry the mark of a PDF."""


@dataclass
class Checked:
    """One file as it was read: everything said about it and every copy come from these bytes."""
    path: Path
    data: bytes
    zone: int | None
    answer: dict
    groups: list = field(default_factory=list)


@dataclass
class CheckedText:
    """A text as it was read. text and report are what the page shows: after saving or copying, those of the copy."""
    path: Path | None                                 # None: pasted; it is only in memory
    zone: int | None
    text: str
    codec: str
    report: text_hidden.Report
    loose: int = 0                                    # how many characters the box takes out
    turns: bool = False                               # the copy can change the order of right-to-left writing
    as_text: bool = False                             # it carries the mark of a PDF and is none
    keep_out: bool = False                            # pasted, and the clipboard asked to keep it out of the history


@dataclass
class Copy:
    data: bytes
    report: dict
    state: dict                     # check_model.copy_state
    groups: list
    faint: bool


def _check_text(path: Path, data: bytes, zone: int | None, cancel: threading.Event, as_text: bool = False) -> CheckedText:
    text, codec = x.decode(data, path.suffix.lower())
    report = text_hidden.inspect_text(text)
    if cancel.is_set():
        raise CleanCancelled("Cancelled")
    return CheckedText(path, zone, text, codec, report, x.removable(text, report), text_hidden.turns(text, report), as_text)


def check_pasted(text: str, keep_out: bool, cancel: threading.Event) -> CheckedText:
    report = text_hidden.inspect_text(text)
    if cancel.is_set():
        raise CleanCancelled("Cancelled")
    return CheckedText(None, None, text, "", report, x.removable(text, report), text_hidden.turns(text, report), keep_out=keep_out)


def clean_pasted(src: CheckedText, also: bool) -> CheckedText | None:
    text = text_hidden.clean_text(src.text, also)
    return None if text is None else CheckedText(None, None, text, "", text_hidden.inspect_text(text), keep_out=src.keep_out)


def save_text(src: CheckedText, also: bool, folder: Path) -> tuple[CheckedText, tuple] | None:
    """(the copy, the answer of write_new), or None when there is no copy that passes its check."""
    text = text_hidden.clean_text(src.text, also)
    if text is None:
        return None
    ending = src.path.suffix
    wrote = runner.write_new(text.encode(src.codec), folder, copy_stem(src.path, ending), ending, src.zone)
    return CheckedText(src.path, src.zone, text, src.codec, text_hidden.inspect_text(text), as_text=src.as_text), wrote


def check_file(path: Path, cancel: threading.Event, isolated: bool) -> Checked | CheckedText:
    if path.stat().st_size > runner.MAX_BYTES:
        raise TooLarge("too large")
    zone = runner.zone_of(path)
    data, _snap = runner.read_snapshot(path)
    marked = b"%PDF-" in data[:1024]
    # A text can mention the mark, but no PDF is without objects. What may be a PDF is never passed on to the check of text,
    # also when its reader fails: "nothing found" would be wrong then.
    if path.suffix.lower() != ".pdf" and not (marked and b"obj" in data):
        return _check_text(path, data, zone, cancel, as_text=marked)
    try:
        answer = runner.inspect_bytes(data, cancel, isolated=isolated)
    except CleanCancelled:
        raise
    except CleanError as e:
        if not e.code and not marked:
            raise NotAPdf("not a PDF") from e
        raise
    return Checked(path, data, zone, answer, c.groups(answer))


def make_copy(src: Checked, faint: bool, folder: Path, cancel: threading.Event, isolated: bool) -> Copy | str:
    """The copy after its second check, by a helper that has not seen the original; or the sentence that says why there is none."""
    output.check_out_dir(folder)                      # before minutes of work, not after
    data, report = runner.unhide_bytes(src.data, faint, cancel, isolated=isolated)
    try:
        second = runner.inspect_bytes(data, cancel, isolated=isolated)
    except CleanCancelled:
        raise
    except CleanError as e:
        if e.code == errors.NOT_ISOLATED:
            raise
        return c.NOT_FINISHED
    if not c.copy_passes(src.answer, report, second, faint):
        return c.STILL_FOUND
    state = c.copy_state(report, second)
    return Copy(data, report, state, c.groups(state), faint)


def copy_stem(path: Path, ending: str = ".pdf") -> str:
    """NAME.copy, shortened so that " (9999)" and the ending still fit the 255 characters Windows allows for a name."""
    stem = path.stem
    while stem and len((stem + ".copy (9999)" + ending).encode("utf-16-le", "surrogatepass")) > 510:
        stem = stem[:-1]
    return stem.rstrip(". ") + ".copy"


class _Bridge(QObject):
    done = Signal(object, object, object)             # job, result, error


class _Job:
    def __init__(self, then):
        self.cancel = threading.Event()
        self.then = then                              # called with (result, error) in the window's thread


class PageView(QWidget):
    """The picture of one page, fitted into the space, with the places of the findings outlined."""
    boxClicked = Signal(int)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(160, 160)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setFocusPolicy(Qt.StrongFocus)
        self.image: QImage | None = None
        self.message = ""
        self.boxes: list[tuple[int, tuple]] = []      # (finding, box as fractions of the page)
        self.current = -1

    def sizeHint(self) -> QSize:
        return QSize(360, 420)

    def show_message(self, text: str) -> None:
        self.image, self.message = None, text
        self.update()

    def show_picture(self, image: QImage) -> None:
        self.image, self.message = image, ""
        self.update()

    def set_boxes(self, boxes, current: int) -> None:
        self.boxes, self.current = list(boxes), current
        self.update()

    def page_rect(self) -> QRectF:
        """Where the page is drawn."""
        if self.image is None or self.image.isNull():
            return QRectF()
        w, h = self.image.width(), self.image.height()
        k = min((self.width() - 2) / w, (self.height() - 2) / h)
        return QRectF((self.width() - w * k) / 2, (self.height() - h * k) / 2, w * k, h * k)

    def place(self, box) -> QRectF:
        """A box on the widget, cut at the edge of the page; empty when nothing of it is on the page."""
        x0, y0, x1, y1 = (min(max(float(v), 0.0), 1.0) for v in box)
        if x1 <= x0 or y1 <= y0:
            return QRectF()
        r = self.page_rect()
        return QRectF(r.x() + x0 * r.width(), r.y() + y0 * r.height(), (x1 - x0) * r.width(), (y1 - y0) * r.height())

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        pal = self.palette()
        if self.image is None:
            p.setPen(pal.color(QPalette.Text))
            p.drawText(self.rect().adjusted(8, 8, -8, -8), int(Qt.AlignCenter | Qt.TextWordWrap), self.message)
        else:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            r = self.page_rect()
            p.drawImage(r, self.image)
            p.setPen(QPen(pal.color(QPalette.Mid), 1)); p.setBrush(Qt.NoBrush); p.drawRect(r)
            light = tokens.COLORS["light"]             # the page brings its own colours, so the outline does not follow the theme
            hc = high_contrast_active()
            line = pal.color(QPalette.Highlight) if hc else QColor(light["accent"])
            halo = pal.color(QPalette.Base) if hc else QColor(light["surface"])
            for n, box in sorted(self.boxes, key=lambda x: x[0] == self.current):
                at = self.place(box)
                if at.isEmpty():
                    continue
                at = at.adjusted(-2, -2, 2, 2)
                width = tokens.FOCUS["width"] if n == self.current else 1
                p.setPen(QPen(halo, width + 2)); p.drawRect(at)
                p.setPen(QPen(line, width, Qt.SolidLine if n == self.current else Qt.DashLine)); p.drawRect(at)
        if self.hasFocus():
            p.setPen(QPen(pal.color(QPalette.Highlight), tokens.FOCUS["width"])); p.setBrush(Qt.NoBrush)
            p.drawRect(self.rect().adjusted(1, 1, -1, -1))
        p.end()

    def box_at(self, pos: QPointF) -> int:
        """The finding under this point, the smallest box first; -1 for none."""
        hits = [(at.width() * at.height(), n) for n, box in self.boxes if (at := self.place(box).adjusted(-3, -3, 3, 3)).contains(pos) and not self.place(box).isEmpty()]
        return min(hits)[1] if hits else -1

    def mousePressEvent(self, e) -> None:
        n = self.box_at(e.position())
        if n >= 0:
            self.boxClicked.emit(n)
        super().mousePressEvent(e)


class _Tree(QTreeWidget):
    opened = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("findingTree")
        self.setHeaderHidden(True); self.setColumnCount(1)
        self.setTabKeyNavigation(False)                # Tab leaves the list
        self.setUniformRowHeights(True); self.setIndentation(tokens.SPACE[3])
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setMinimumHeight(96)

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and not e.modifiers():
            self.opened.emit()
        else:
            super().keyPressEvent(e)


class TextDialog(QDialog):
    """The whole text of one finding, as plain text."""

    def __init__(self, parent, text: str):
        super().__init__(parent)
        self.setObjectName("fullText")
        self.setWindowTitle(tr("Full text"))
        self.resize(560, 420)
        box = QVBoxLayout(self)
        self.textEdit = QPlainTextEdit(); self.textEdit.setReadOnly(True); self.textEdit.setPlainText(text)
        self.textEdit.setAccessibleName(tr("Text of the selected finding")); self.textEdit.setTabChangesFocus(True)
        box.addWidget(self.textEdit, 1)
        _close_row(self, box)


class AboutCheckDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("aboutCheck")
        self.setWindowTitle(dyn(c.ABOUT_TITLE))
        self.resize(560, 420)
        box = QVBoxLayout(self)
        self.aboutText = QTextBrowser(); self.aboutText.setAccessibleName(dyn(c.ABOUT_TITLE))
        self.aboutText.setPlainText("\n\n".join(tr(t) for t in (*c.ABOUT, *x.ABOUT)))
        box.addWidget(self.aboutText, 1)
        _close_row(self, box)


def _close_row(dialog: QDialog, box: QVBoxLayout) -> None:
    row = QHBoxLayout(); row.addStretch(1)
    dialog.closeBtn = QPushButton(tr("Close")); dialog.closeBtn.setDefault(True); dialog.closeBtn.setProperty("primary", True)
    dialog.closeBtn.clicked.connect(dialog.accept)
    row.addWidget(dialog.closeBtn); box.addLayout(row)


class CheckPage(QWidget):
    """States: "empty", "ask" (Windows can't isolate the reader: go on without?), "checking", "failed" (nothing to show), "found" (the result), "making", "ready" (a copy that is not
    saved yet), "saving", "saved"."""

    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        self.state = "empty"
        self.opened: Path | None = None                # the file on the page, also while it is read or when that failed
        self.checked: Checked | CheckedText | None = None
        self.copy: Copy | None = None
        self.saved: Path | None = None
        self.isolated = True                           # False: the user agreed to do without, for the loaded file only
        self._resume = self._undo = lambda: None       # after the question: go on / leave it
        self.folder: Path | None = None               # chosen after a failed save
        self.page = 1
        self._at = 0                                   # the finding that was selected when the copy was asked for
        self._job: _Job | None = None
        self._picture: _Job | None = None
        self._pictures: dict[tuple[bool, int], QImage] = {}
        self._items: list[QTreeWidgetItem] = []        # the findings in order, without what was not checked
        self._pool = concurrent.futures.ThreadPoolExecutor(max_workers=2)
        self._bridge = _Bridge(); self._bridge.done.connect(self._job_done)
        self._paused = False                           # a picture was given up for a helper of another page
        self._ticks = 0
        self._ticker = QTimer(self); self._ticker.setInterval(1000); self._ticker.timeout.connect(self._tick)
        self._wait = QTimer(self); self._wait.setSingleShot(True); self._wait.setInterval(tokens.FEEDBACK_MS)
        self._wait.timeout.connect(self._ask_picture)
        self.setObjectName("page_check")
        self._build()
        self._show_state("empty")

    # ---- layout
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        self.pageTitle = QLabel(dyn(m.TITLES["check"][0])); self.pageTitle.setObjectName("pageTitle")
        outer.addWidget(self.pageTitle)
        top = QHBoxLayout()
        self.fileLabel = QLabel(""); self.fileLabel.setObjectName("checkFile"); self.fileLabel.setMinimumWidth(60)
        self.fileLabel.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.chooseBtn = self._button("Choose file...", self.pick)
        self.pasteBtn = self._button("Paste text", self.paste)
        top.addWidget(self.fileLabel, 1); top.addWidget(self.pasteBtn); top.addWidget(self.chooseBtn)
        outer.addLayout(top)
        self.banner = QLabel(""); self.banner.setObjectName("resultBanner"); self.banner.setWordWrap(True)
        outer.addWidget(self.banner)

        self.view = QStackedWidget(); outer.addWidget(self.view, 1)
        self.emptyState = EmptyCard()
        self.emptyPasteBtn = self.emptyState.folderBtn          # the second button of the card
        self.emptyPasteBtn.setText(tr("Paste text")); self.emptyPasteBtn.setAccessibleName(tr("Paste text"))
        self.emptyPasteBtn.clicked.connect(self.paste)
        self._clip_changed = False                     # something else was copied while a pasted text was cleaned
        QApplication.clipboard().dataChanged.connect(self._clipboard_changed)          # only that it changed; nothing is read
        QShortcut(QKeySequence(QKeySequence.Paste), self, activated=self.paste)          # only while this page shows
        self.emptyState.addBtn.setText(tr("Choose file...")); self.emptyState.addBtn.setAccessibleName(tr("Choose file"))
        self.emptyState.addBtn.clicked.connect(self.pick)
        first = QWidget(); fl = QVBoxLayout(first); fl.setContentsMargins(0, 0, 0, 0); fl.addWidget(self.emptyState, 1)
        self.emptyAboutBtn = self._link("Learn more", self.show_about)
        fl.addWidget(self.emptyAboutBtn, 0, Qt.AlignHCenter)
        self.view.addWidget(first)
        self.panes = QWidget(); pl = QHBoxLayout(self.panes); pl.setContentsMargins(0, 0, 0, 0); pl.setSpacing(tokens.SPACE[3])
        self.view.addWidget(self.panes)
        self.waiting = QWidget(); self.view.addWidget(self.waiting)
        self.question = QWidget(); ql = QVBoxLayout(self.question); ql.setContentsMargins(0, 0, 0, 0)
        self.isolation = IsolationQuestion("Read this file without isolation"); self.isolation.box.toggled.connect(self._sync)
        ql.addWidget(self.isolation); ql.addStretch(1); self.view.addWidget(self.question)

        left = QWidget(); ll = QVBoxLayout(left); ll.setContentsMargins(0, 0, 0, 0)
        self.reviewLabel = QLabel(""); self.reviewLabel.setObjectName("reviewLines"); self.reviewLabel.setWordWrap(True)
        self.reviewLabel.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.reviewScroll = QScrollArea(); self.reviewScroll.setWidgetResizable(True); self.reviewScroll.setFrameShape(QFrame.NoFrame)
        self.reviewScroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); self.reviewScroll.setWidget(self.reviewLabel)
        self.reviewScroll.setAccessibleName(tr("Before you save the copy"))
        ll.addWidget(self.reviewScroll, 2)
        self.tree = _Tree(); self.tree.setAccessibleName(tr("Findings"))
        self.tree.currentItemChanged.connect(self._row_changed); self.tree.opened.connect(self.show_full_text)
        self.nothingLabel = QLabel(tr("Nothing to list."))
        ll.addWidget(self.nothingLabel); ll.addWidget(self.tree, 3)
        self.stepRow = QWidget(); sl = QHBoxLayout(self.stepRow); sl.setContentsMargins(0, 0, 0, 0)
        self.prevBtn = self._button("<", lambda: self._step(-1), "Previous finding")
        self.nextBtn = self._button(">", lambda: self._step(1), "Next finding")
        self.countLabel = QLabel("")
        self.fullTextBtn = self._button("Full text...", self.show_full_text)
        for w in (self.prevBtn, self.countLabel, self.nextBtn):
            sl.addWidget(w)
        sl.addStretch(1); sl.addWidget(self.fullTextBtn)
        ll.addWidget(self.stepRow)
        self.detail = QPlainTextEdit(); self.detail.setReadOnly(True); self.detail.setMaximumHeight(104); self.detail.setTabChangesFocus(True)
        self.detail.setAccessibleName(tr("Text of the selected finding"))
        ll.addWidget(self.detail)
        self.faintCheck = WrapCheckBox(""); self.faintCheck.toggled.connect(self._sync)
        ll.addWidget(self.faintCheck)
        self.noteLabel = QLabel(""); self.noteLabel.setWordWrap(True); ll.addWidget(self.noteLabel)
        self.aboutBtn = self._link("Learn more", self.show_about); ll.addWidget(self.aboutBtn, 0, Qt.AlignLeft)
        pl.addWidget(left, 2)

        right = QWidget(); rl = QVBoxLayout(right); rl.setContentsMargins(0, 0, 0, 0)
        self.picture = PageView(); self.picture.boxClicked.connect(self._select_finding)
        rl.addWidget(self.picture, 1)
        self.placeLabel = QLabel(tr("No place to mark on the page.")); self.placeLabel.setWordWrap(True); rl.addWidget(self.placeLabel)
        prow = QHBoxLayout()
        self.pagePrevBtn = self._button("<", lambda: self._turn(-1), "Previous page")
        self.pageNextBtn = self._button(">", lambda: self._turn(1), "Next page")
        self.pageLabel = QLabel(""); self.pageLabel.setAlignment(Qt.AlignCenter)
        self.retryBtn = self._button("Try again", self._ask_picture)
        prow.addStretch(1)
        for w in (self.pagePrevBtn, self.pageLabel, self.pageNextBtn, self.retryBtn):
            prow.addWidget(w)
        prow.addStretch(1); rl.addLayout(prow)
        self.excerpt = QPlainTextEdit(); self.excerpt.setReadOnly(True); self.excerpt.setTabChangesFocus(True)
        self.excerpt.setAccessibleName(tr("Text around the finding"))
        self.right = QStackedWidget(); self.right.addWidget(right); self.right.addWidget(self.excerpt)
        pl.addWidget(self.right, 3)
        for key, by in ((Qt.Key_PageUp, -1), (Qt.Key_PageDown, 1)):
            QShortcut(QKeySequence(key), self.picture, activated=lambda d=by: self._turn(d), context=Qt.WidgetShortcut)

        self.busyLabel = QLabel(""); outer.addWidget(self.busyLabel)
        self.busyBar = PercentBar(); self.busyBar.bar.setRange(0, 0); self.busyBar.bar.setAccessibleName(tr("Progress")); outer.addWidget(self.busyBar)
        foot = QHBoxLayout()
        self.statusSlot = QVBoxLayout(); foot.addLayout(self.statusSlot, 1)
        self.undoBtn = self._button("Back", lambda: self._undo())
        self.backBtn = self._button("Back to findings", self.back_to_findings)
        self.folderBtn = self._button("Choose folder...", self.choose_folder)
        self.cancelBtn = self._button("Cancel", self.cancel)
        self.primaryBtn = self._button("Make copy", self.press_primary); self.primaryBtn.setProperty("primary", True)
        for b in (self.undoBtn, self.backBtn, self.folderBtn, self.cancelBtn, self.primaryBtn):
            foot.addWidget(b)
        outer.addLayout(foot)
        QShortcut(QKeySequence(Qt.Key_Escape), self, activated=self.cancel, context=Qt.WidgetWithChildrenShortcut)
        order = [self.emptyState.addBtn, self.emptyPasteBtn, self.emptyAboutBtn, self.pasteBtn, self.chooseBtn, self.reviewScroll, self.tree, self.prevBtn, self.nextBtn, self.fullTextBtn,
                 self.detail, self.faintCheck, self.aboutBtn, self.excerpt, self.picture, self.pagePrevBtn, self.pageNextBtn, self.retryBtn, self.isolation.more,
                 self.isolation.box, self.undoBtn, self.backBtn,
                 self.folderBtn, self.cancelBtn, self.primaryBtn]
        for a, b in zip(order, order[1:]):
            QWidget.setTabOrder(a, b)

    def _button(self, text: str, slot, name: str = "") -> QPushButton:
        b = QPushButton(dyn(text)); b.setAccessibleName(dyn(name or text.rstrip("."))); b.setMinimumHeight(tokens.TARGET["button_h"])
        if name:
            b.setToolTip(dyn(name)); b.setMaximumWidth(tokens.TARGET["button_h"] + tokens.SPACE[4])
        b.clicked.connect(lambda _on=False: slot())
        return b

    def _link(self, text: str, slot) -> QPushButton:
        b = link_button(QPushButton(dyn(text))); b.setAccessibleName(dyn(text)); b.clicked.connect(lambda _on=False: slot())
        return b

    # ---- jobs
    def _start(self, work, then) -> _Job:
        job = _Job(then)
        bridge = self._bridge

        def run():
            result = error = None
            try:
                result = None if job.cancel.is_set() else work(job.cancel)
            except Exception as e:  # never leave the page stuck in "checking"
                error = e
            try:
                bridge.done.emit(job, result, error)
            except RuntimeError:                       # the window is gone
                pass
        self._pool.submit(run)
        return job

    def _job_done(self, job: _Job, result, error) -> None:
        if job is self._picture:
            self._picture = None
        elif job is self._job:
            self._job = None
            self._ticker.stop()
            self.win._set_busy(False)
            if self.win.statusLine.text() == tr(BUSY_TEXT):
                self.win.set_status("Ready")
        else:
            return                                     # an answer nobody waits for any more
        if result is None and error is None and job.cancel.is_set():       # cancelled before a thread took it up
            error = CleanCancelled("Cancelled")
        job.then(result, error)
        if self.win._closing and self._job is None:
            self.win.close()

    def _run(self, state: str, work, then) -> None:
        self._drop_picture()
        self._ticks = 0
        self.win._set_busy(True)
        self._show_state(state)
        self._ticker.start()
        self._job = self._start(work, then)

    def _tick(self) -> None:
        self._ticks += 1
        self.busyLabel.setText(trf("%1 %N2 s", self._busy_text(), str(self._ticks)))

    def _busy_text(self) -> str:
        if self.state == "saving" and self._is_text() and self.checked.path is None:
            return tr("Checking...")
        return tr({"checking": "Checking...", "making": "Making the copy and checking it...", "saving": "Saving..."}.get(self.state, ""))

    def cancel(self) -> None:
        if self._job is not None and self.state in ("checking", "making"):
            self._job.cancel.set()
            self.cancelBtn.setEnabled(False)

    def stop(self) -> bool:
        """The window is closing: stop every helper. True while a job still has to come back first."""
        self._drop_picture()
        if self._job is not None:
            if self.state != "saving":
                self._job.cancel.set()
            return True
        self._pool.shutdown(wait=False, cancel_futures=True)
        return False

    def add_button(self) -> QPushButton:
        return self.emptyState.addBtn

    def set_drop_active(self, on: bool, refused: bool = False) -> None:
        state = "" if not on else "refused" if refused or self.unsaved() else "ok"
        if self.emptyState.property("dropState") != state:
            self.emptyState.setProperty("dropState", state)
            self.emptyState.style().unpolish(self.emptyState); self.emptyState.style().polish(self.emptyState)

    # ---- a file comes in
    def pick(self) -> None:
        if self._refused():
            return
        name, _ = QFileDialog.getOpenFileName(self, tr("Choose file"), "", tr("PDF and text files") + " (*.pdf *.txt *.md *.csv *.json *.html *.xml *.py *.js);;"
                                              + tr("All files") + " (*)")
        if name:
            self.open_path(Path(name))

    def paste(self) -> None:
        """The clipboard is read here and nowhere else on this page: after a click or the key for pasting."""
        if self._refused():
            return
        data = QApplication.clipboard().mimeData()
        files = [Path(u.toLocalFile()) for u in data.urls() if u.isLocalFile()] if data.hasUrls() else []
        if files:                                      # copied in the file manager
            self.add_paths(files)
            return
        text, keep_out = data.text(), kept_out(data)
        if not text:
            self.win.set_status("The clipboard holds no text.")
            return
        if len(text) > x.LIMIT or len(text.encode("utf-8", "surrogatepass")) > x.LIMIT:
            self.win.set_status(x.TOO_LARGE)
            return
        self._clear(None)
        self.fileLabel.setText(tr("Pasted text")); self.fileLabel.setToolTip("")
        self._run("checking", lambda stop: check_pasted(text, keep_out, stop), lambda got, error: self._check_done(None, got, error))

    def unsaved(self) -> bool:
        """A copy exists only in memory: it must not be lost to another file or a new window."""
        return self.copy is not None and self.saved is None

    def _refused(self) -> bool:
        if self.win.busy:
            self.win.set_status(BUSY_TEXT)
            return True
        if self.unsaved():
            self.win.set_status("Save the copy or go back to the findings first.")
            return True
        return False

    def add_paths(self, paths: list[Path]) -> int:
        if not paths or self._refused():
            return 0
        if len(paths) != 1 or paths[0].is_dir():
            self.win.set_status("Check one file at a time.")
            return 0
        self.open_path(paths[0])
        return 1

    def open_path(self, path: Path) -> None:
        self._clear(path)
        self._name(path)
        self._check(path)

    def _clear(self, path: Path | None) -> None:
        had = self.checked is not None
        self.opened = path
        self.checked = self.copy = self.saved = self.folder = None
        self.isolated = True
        self._pictures.clear()
        self.tree.blockSignals(True); self.tree.clear(); self.tree.blockSignals(False)
        self._items = []
        self.excerpt.clear(); self.detail.clear()
        self.faintCheck.setChecked(False)
        self.win.set_status("Previous results cleared." if had else "Ready")

    def _check(self, path: Path) -> None:
        isolated = self.isolated
        self._run("checking", lambda stop: check_file(path, stop, isolated), lambda got, error: self._check_done(path, got, error))

    # ---- the question, when Windows can't isolate the reader
    def _ask(self, resume, undo=None) -> None:
        """resume: go on once the user has agreed. undo: back to what was shown; without it only another file can be chosen."""
        self._drop_picture()
        self._resume, self._undo = resume, undo or (lambda: None)
        self._show_state("ask")
        self.undoBtn.setVisible(undo is not None)
        self.isolation.ask()

    def _go_on(self) -> None:
        if self.isolation.box.isChecked():
            self.isolated = False
            self._resume()

    def _return_to(self, state: str, then=lambda: None) -> None:
        self._show_state(state)
        then()

    def _name(self, path: Path) -> None:
        self.fileLabel.setText(c.one_line(path.name)); self.fileLabel.setToolTip(safe_tip(c.visible_text(str(path))))

    def _check_done(self, path: Path | None, result: Checked | None, error) -> None:
        if getattr(error, "code", None) == errors.NOT_ISOLATED:
            self._ask(lambda: self._check(path))
            return
        if isinstance(error, CleanCancelled):
            self._show_state("empty")
            self.win.set_status("Cancelled. Nothing was changed.")
            self.emptyState.addBtn.setFocus()
            return
        if isinstance(result, CheckedText):
            self.checked = result
            self._show_text(x.verdict(result.report), tr(x.AS_TEXT) if result.as_text else "")
            return
        if result is not None and c.verdict(result.answer).checked:
            self.checked = result
            self._show_findings()
            return
        text = c.CHECK_FAILED
        if isinstance(error, TooLarge):
            text = "This PDF is larger than 256 MB, so it can't be checked." if path.suffix.lower() == ".pdf" else x.TOO_LARGE
        elif isinstance(error, x.NotText):
            text = str(error)
        elif isinstance(error, NotAPdf):
            text = "This file can't be opened as a PDF."
        elif isinstance(error, OSError):
            text = "This file can't be read."
        elif isinstance(error, CleanError):
            text = c.failure(error.code, False)
        self._show_state("failed", tr(text))
        _announce(self.emptyState, tr(text))
        self.emptyState.addBtn.setFocus()

    # ---- what the page shows
    def _show_state(self, state: str, text: str = "") -> None:
        """The parts that are visible in a state; the lists are filled by the caller."""
        self.state = state
        busy = state in ("checking", "making", "saving")
        panes = state in ("found", "making", "ready", "saving", "saved")
        self.view.setCurrentWidget(self.panes if panes else self.waiting if busy else self.question if state == "ask" else self.view.widget(0))
        self.panes.setEnabled(not busy)
        if state == "failed":
            self.emptyState.set_texts(text, "")
        else:
            self.emptyState.set_texts(tr("Drop one PDF or text file to check it"), tr("Looks for text that programs read and you don't see."))
        self.fileLabel.setVisible(state != "empty")
        for b in (self.chooseBtn, self.pasteBtn):
            b.setVisible(panes and not busy or state == "ask")
        self.undoBtn.setVisible(False)
        self.banner.setVisible(panes and bool(self.banner.text()))
        self.busyLabel.setVisible(busy); self.busyBar.setVisible(busy); self.busyLabel.setText(self._busy_text() if busy else "")
        self.cancelBtn.setVisible(state in ("checking", "making")); self.cancelBtn.setEnabled(True)
        copy = state in ("ready", "saving")
        self.reviewScroll.setVisible(copy)
        self.right.setCurrentIndex(1 if self._is_text() else 0)
        self.backBtn.setVisible(state == "ready"); self.folderBtn.setVisible(state in ("ready", "found") and self.folder is not None)
        self.primaryBtn.setVisible(state in ("ready", "saved", "ask"))
        self.primaryBtn.setText(tr("Continue") if state == "ask" else tr("Save copy") if copy or state == "found" and self._is_text() else tr("Show in folder") if state == "saved" else tr("Make copy"))
        if self._is_text() and self.checked.path is None and panes:
            self.primaryBtn.setText(tr("Copy clean text"))
        self.primaryBtn.setAccessibleName(self.primaryBtn.text())
        if state in ("checking", "making"):
            self.cancelBtn.setFocus()
        self._sync()

    def _sync(self) -> None:
        """What depends on the box and on the kind of file."""
        if self._is_text():
            self._sync_text()
            return
        a = self.checked.answer if self.checked else None
        found = self.state == "found" and a is not None
        self.primaryBtn.setEnabled(self.state != "ask" or self.isolation.box.isChecked())
        self.faintCheck.setVisible(bool(found and a["faint"] and not a["no_copy"]))
        self.aboutBtn.setVisible(self.state in ("found", "ready"))
        lines: list[str] = []
        if found:
            self.primaryBtn.setVisible(c.can_copy(a, self.faintCheck.isChecked()))
            if a["no_copy"]:
                lines.append(tr(c.NO_COPY[a["no_copy"]]))
            elif a["layers"]:
                lines.append(tr("In a copy, scanned pages lose their searchable text."))
        self.noteLabel.setText("\n".join(lines)); self.noteLabel.setVisible(bool(lines))
        self._fit()

    def _fit(self) -> None:
        """A short window leaves the strip with the text out; "Full text..." stays."""
        shows = self.state in ("found", "saved", "ready") and bool(self._items)
        if self._is_text():                            # the excerpt shows the place; this strip only what the characters say
            r = self._row()
            shows = shows and bool(r and r.text)
        self.detail.setVisible(shows and self.state != "ready" and self.height() >= tokens.COMPACT_H)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._fit()

    def _set_banner(self, v: c.Verdict, before: str = "") -> None:
        text = i18n.join([x for x in (before, *(trf(*line) for line in v.lines)) if x])
        self.banner.setText(("⚠ " if v.warning else "") + text)
        self.banner.setProperty("level", "warning" if v.warning else "")
        if high_contrast_active():      # the token sheet is not applied: system colours only
            self.banner.setStyleSheet("QLabel#resultBanner { border-left: 4px solid palette(window-text); padding: 8px 12px; }")
        self.banner.style().unpolish(self.banner); self.banner.style().polish(self.banner)
        _announce(self.banner, self.banner.text())

    def _show_findings(self) -> None:
        a = self.checked.answer
        self._set_banner(c.verdict(a))
        self.faintCheck.setText(trf("Also remove faint text (%1)", str(len(a["faint"]))))
        self.page = 1
        self._show_state("found")
        self._fill(self.checked.groups)
        (self.tree if self._items else self.chooseBtn).setFocus()

    # ---- plain text
    def _is_text(self) -> bool:
        return isinstance(self.checked, CheckedText)

    def _show_text(self, v: c.Verdict, before: str = "", state: str = "found") -> None:
        t = self.checked
        self._set_banner(v, before)
        self.faintCheck.setText(trf("Also remove characters that can hide data (%1)", str(t.loose)))
        self._show_state(state)
        self._fill(x.groups(t.text, t.report))
        (self.primaryBtn if state == "saved" else self.tree if self._items else self.chooseBtn).setFocus()

    def _sync_text(self) -> None:
        t = self.checked
        found = self.state == "found"
        also = found and t.loose > 0
        copies = bool(t.report.hidden) or also and self.faintCheck.isChecked()
        self.primaryBtn.setEnabled(True)
        self.primaryBtn.setVisible(self.state == "saved" or found and copies)
        self.folderBtn.setVisible(found and copies and self.folder is not None)
        self.faintCheck.setVisible(also)
        self.aboutBtn.setVisible(found)
        lines = [x.ALSO_WARNING] if also and self.faintCheck.isChecked() else [x.ORDER_WARNING] if found and t.turns else []
        if found:
            lines += x.notes(t.path.suffix.lower() if t.path else None, copies, t.report)
        self.noteLabel.setText("\n".join(tr(line) for line in lines)); self.noteLabel.setVisible(bool(lines))
        self._fit()

    def _show_place(self, r: c.Row | None) -> None:
        t = self.checked
        if r is None or not r.span:                    # a group, or the row that counts the rest
            self.excerpt.setExtraSelections([])
            if not self._items:
                self.excerpt.setPlainText(x.excerpt(t.text, t.report, (0, 0))[2])
            return
        before, marked, after = x.excerpt(t.text, t.report, r.span)
        self.excerpt.setPlainText(before + marked + after)
        at = QTextCursor(self.excerpt.document())      # its positions count UTF-16 units
        start, length = (len(s.encode("utf-16-le", "surrogatepass")) // 2 for s in (before, marked))
        at.setPosition(start); at.setPosition(start + length, QTextCursor.KeepAnchor)
        mark = QTextEdit.ExtraSelection(); mark.cursor = at
        pal = self.palette()
        mark.format.setBackground(pal.color(QPalette.Highlight)); mark.format.setForeground(pal.color(QPalette.HighlightedText))
        self.excerpt.setExtraSelections([mark])
        view = QTextCursor(at); view.setPosition(start); self.excerpt.setTextCursor(view)
        self.excerpt.centerCursor()

    def save_checked_text(self) -> None:
        src, also = self.checked, self.faintCheck.isChecked()
        if self.win.busy or not self.primaryBtn.isVisibleTo(self):
            return
        if src.path is None:
            self._clip_changed = False
            self._run("saving", lambda _stop: clean_pasted(src, also), self._text_cleaned)
            return
        folder = self.folder or src.path.parent
        self._run("saving", lambda _stop: save_text(src, also, folder), self._text_saved)

    def _text_cleaned(self, result: CheckedText | None, _error) -> None:
        failed = "Nothing was copied: the clipboard has changed. Press \"Copy clean text\" again to replace what is on it." if self._clip_changed else ""
        if result is None:
            self.win._closing = False                  # the answer would not be seen
            self._no_text_copy()
            return
        if not failed and not copy_text(result.text, result.keep_out):
            failed = NOT_COPIED
        if failed:
            self.win._closing = False
            self._show_state("found")
            self.win.set_status(failed)
            self.primaryBtn.setFocus()
            return
        self.checked = result
        self._show_text(x.copy_verdict(result.report), tr("Copied."), "saved")

    def copy_again(self) -> None:
        self.win.set_status("Copied." if copy_text(self.checked.text, self.checked.keep_out) else NOT_COPIED)

    def _clipboard_changed(self) -> None:
        self._clip_changed = True

    def _no_text_copy(self) -> None:
        self._set_banner(c.Verdict(x.verdict(self.checked.report).lines), tr(x.NO_COPY))
        self._show_state("found")
        self.tree.setFocus()

    def _text_saved(self, result, error) -> None:
        src = self.checked
        if result is None:
            self.win._closing = False                  # the answer would not be seen
            if error is None:
                self._no_text_copy()
            else:
                self.folder = self.folder or src.path.parent
                self._show_state("found")
                self.win.set_status(self._save_failed(error))
                self.folderBtn.setFocus()
            return
        self.checked, (self.saved, numbered, marked) = result
        said = [trf("Saved %1.", c.one_line(self.saved.name)), *([tr(x.AS_TEXT)] if src.as_text else [])]
        self._show_text(x.copy_verdict(self.checked.report), i18n.join(said), "saved")
        self._say_saved(numbered, marked)

    def _fill(self, groups) -> None:
        """The list; the first finding is selected, so its text and its place are seen at once."""
        self.tree.blockSignals(True)
        self.tree.clear(); self._items = []
        for g in groups:
            top = QTreeWidgetItem([trf(*g.title)]); top.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            top.setData(0, ROW_ROLE, g.rows[0].page if g.rows else 0)
            for r in g.rows:
                it = QTreeWidgetItem(top, [trf(*r.line)])
                it.setData(0, ROW_ROLE, r)
                if r.finding:
                    it.setData(0, NUMBER_ROLE, len(self._items)); self._items.append(it)
                if r.text:
                    it.setToolTip(0, safe_tip(c.one_line(r.text, c.TIP)))
            self.tree.addTopLevelItem(top)
        self.tree.expandAll()
        total = len(self._items)
        for n, it in enumerate(self._items, 1):
            r = it.data(0, ROW_ROLE)
            it.setData(0, Qt.AccessibleTextRole, trf("%1, %N2 of %N3", it.text(0), str(n), str(total)) if self._is_text()
                       else trf("Page %N1, %2, %N3 of %N4", str(r.page), it.text(0), str(n), str(total)))
        self.tree.blockSignals(False)
        self.tree.setVisible(bool(groups)); self.nothingLabel.setVisible(not groups and self.state != "ready")
        self.stepRow.setVisible(bool(self._items))
        if self._items:
            self.tree.setCurrentItem(self._items[0])
        else:
            self._row_changed(None)
        self._fit()

    # ---- list and picture
    def _row(self):
        it = self.tree.currentItem()
        r = it.data(0, ROW_ROLE) if it is not None else None
        return r if isinstance(r, c.Row) else None

    def _row_changed(self, it, _before=None) -> None:
        r = self._row()
        n = self._number(it)
        self.countLabel.setText(trf("%N1 of %N2", str(n + 1), str(len(self._items))) if n >= 0 else "")
        self.prevBtn.setEnabled(self._near(-1) >= 0); self.nextBtn.setEnabled(self._near(1) >= 0)
        self.fullTextBtn.setEnabled(bool(r and r.text))
        self.detail.setPlainText(self._full_text(r, STRIP) if r else "")
        if self._is_text():
            self._show_place(r)
            self._fit()
            return
        page = r.page if r else it.data(0, ROW_ROLE) if it is not None else self.page
        self.show_page(page or self.page)

    def _full_text(self, r: c.Row, limit: int = DIALOG) -> str:
        text = self._cut(r.text, limit)
        if r.drawn is None:
            return text
        return tr("Programs read:") + "\n" + text + "\n\n" + tr("The page shows:") + "\n" + self._cut(r.drawn, limit)

    @staticmethod
    def _cut(text: str, limit: int) -> str:
        shown = c.visible_text(text[:limit], lines=True)
        return shown if len(text) <= limit else shown + "…\n" + trf("Shown in part. Characters in total: %1.", str(len(text)))

    @staticmethod
    def _number(it) -> int:
        """The number of a finding; -1 for a group or a row that is none."""
        n = it.data(0, NUMBER_ROLE) if it is not None else None
        return -1 if n is None else n

    def _near(self, by: int) -> int:
        """The next finding after (by 1) or before (by -1) the current row; -1 when there is none."""
        it = self.tree.currentItem()
        n = self._number(it)
        if n >= 0:
            return n + by if 0 <= n + by < len(self._items) else -1
        if it is None:
            return -1
        top = it.parent() or it                        # no finding: a group, or a row of a group that has none
        at = self.tree.indexOfTopLevelItem(top)
        found = [k for k, x in enumerate(self._items) if (self.tree.indexOfTopLevelItem(x.parent()) >= at) == (by > 0)]
        return (found[0] if by > 0 else found[-1]) if found else -1

    def _step(self, by: int) -> None:
        self._select_finding(self._near(by))

    def _turn(self, by: int) -> None:
        """The page buttons: another page, and its group in the list; the selected finding stays."""
        self.show_page(self.page + by)
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            if top.data(0, ROW_ROLE) == self.page:
                self.tree.scrollToItem(top, QAbstractItemView.PositionAtTop)
                break

    def _select_finding(self, n: int) -> None:
        if 0 <= n < len(self._items):
            self.tree.setCurrentItem(self._items[n]); self.tree.scrollToItem(self._items[n])

    def show_full_text(self) -> None:
        r = self._row()
        if r and r.text:
            TextDialog(self.win, self._full_text(r)).exec()

    def show_about(self) -> None:
        AboutCheckDialog(self.win).exec()

    def _pages(self) -> int:
        return self.checked.answer["pages"] if self.checked and not self._is_text() else 0

    def show_page(self, n: int) -> None:
        total = self._pages()
        if not 1 <= n <= total:
            return
        self.page = n
        self.pageLabel.setText(trf("Page %N1 of %N2", str(n), str(total)))
        self.pagePrevBtn.setEnabled(n > 1); self.pageNextBtn.setEnabled(n < total)
        self.picture.setAccessibleName(trf("Picture of page %1 of %2", str(n), str(total)))
        boxes = [(k, b) for k, it in enumerate(self._items) if (r := it.data(0, ROW_ROLE)).page == n for b in r.boxes]
        cur = self.tree.currentItem()
        k = self._number(cur)
        self.picture.set_boxes(boxes, k)
        self.picture.setAccessibleDescription(trf("Outlined: finding %1 of %2.", str(k + 1), str(len(self._items))) if any(x == k for x, _b in boxes) else "")
        r = self._row()
        self.placeLabel.setVisible(bool(r and r.finding and r.page == n and all(self._off(b) for b in r.boxes)))
        self._want_picture()

    @staticmethod
    def _off(b) -> bool:
        return min(b[2], 1) <= max(b[0], 0) or min(b[3], 1) <= max(b[1], 0)

    def _key(self) -> tuple[bool, int]:
        return self.copy is not None, self.page

    def _drop_picture(self) -> None:
        self._wait.stop()
        if self._picture is not None:
            self._picture.cancel.set(); self._picture = None

    def pause_picture(self) -> None:
        """Another page starts a helper: end the one that draws. The picture is asked for again when this page shows."""
        if self._picture is not None or self._wait.isActive():
            self._drop_picture()
            self._paused = True

    def showEvent(self, e) -> None:
        super().showEvent(e)
        if self._paused:
            self._paused = False
            self._want_picture()

    def _want_picture(self) -> None:
        self.retryBtn.setVisible(False)
        have = self._pictures.get(self._key())
        if have is not None:
            self._drop_picture()
            self.picture.show_picture(have)
            return
        self._drop_picture()
        self.picture.show_message(trf("Loading page %1...", str(self.page)))
        self._wait.start()

    def _ask_picture(self) -> None:
        if self.checked is None or self._is_text():
            return
        self.retryBtn.setVisible(False)
        key, data, n, isolated = self._key(), (self.copy or self.checked).data, self.page, self.isolated
        self.picture.show_message(trf("Loading page %1...", str(n)))
        self._picture = self._start(lambda stop: runner.page_picture(data, n, stop, isolated=isolated),
                                    lambda got, error: self._picture_done(key, got, error))

    def _picture_done(self, key, got, error) -> None:
        if key != self._key():
            return
        if error is not None or got is None:
            self.picture.show_message(trf("Page %1 couldn't be drawn.", str(key[1])))
            self.retryBtn.setVisible(True)
            if getattr(error, "code", None) == errors.NOT_ISOLATED and self._job is None and self.state in ("found", "ready", "saved"):
                was = self.state
                self._ask(lambda: self._return_to(was, self._ask_picture), lambda: self._return_to(was))
            return
        w, h, raw = got
        self._pictures[key] = QImage(raw, w, h, 3 * w, QImage.Format_RGB888).copy()      # rows are packed; the copy owns its bytes
        while len(self._pictures) > KEEP_PICTURES:
            del self._pictures[next(iter(self._pictures))]
        self.picture.show_picture(self._pictures[key])

    # ---- the copy
    def press_primary(self) -> None:
        {"found": self.save_checked_text if self._is_text() else self.make, "ready": self.save, "saved": self.copy_again if self._is_text() and self.checked.path is None else self.show_in_folder, "ask": self._go_on}.get(self.state, lambda: None)()

    def start(self) -> None:
        """The primary button by keyboard while it is not there: say what is missing."""
        if self.state == "ask" and not self.isolation.box.isChecked():
            self.win.set_status("Tick \"Read this file without isolation\" first.")
        elif self.primaryBtn.isVisible():
            self.press_primary()
        elif self.state in ("empty", "failed"):
            self.win.set_status("Choose a file first.")
        elif self._is_text():
            self.win.set_status("Tick \"Also remove characters that can hide data\" first." if self.faintCheck.isVisible()
                                else "No copy to make: these checks found no characters to remove.")
        elif self.checked and self.checked.answer["no_copy"]:
            self.win.set_status(c.NO_COPY[self.checked.answer["no_copy"]])
        elif self.faintCheck.isVisible():
            self.win.set_status("Tick \"Also remove faint text\" first.")
        else:
            self.win.set_status("No copy to make: these checks found no hidden text.")

    def make(self) -> None:
        src, faint = self.checked, self.faintCheck.isChecked()
        if src is None or self.win.busy or not c.can_copy(src.answer, faint):
            return
        self.win.set_status("Ready")
        self._at = max(self._number(self.tree.currentItem()), 0)
        isolated = self.isolated
        self._run("making", lambda stop: make_copy(src, faint, src.path.parent, stop, isolated), self._made)

    def _made(self, result, error) -> None:
        if isinstance(result, Copy):
            self.copy = result
            for key in [k for k in self._pictures if k[0]]:
                del self._pictures[key]
            self._set_banner(c.copy_verdict(result.state), tr("Not saved yet."))
            lines = c.before_saving(self.checked.answer, result.report, result.faint)
            self.reviewLabel.setText("\n\n".join([*(trf(*x) for x in lines), trf("Saves as %1", c.one_line(copy_stem(self.checked.path) + ".pdf"))]))
            self._show_state("ready")
            self._fill(result.groups)
            self.backBtn.setFocus()
            return
        if getattr(error, "code", None) == errors.NOT_ISOLATED:
            self._ask(lambda: self._return_to("found", self.make), lambda: self._return_to("found", lambda: self.show_page(self.page)))
            return
        self._show_state("found")
        self.show_page(self.page)
        if isinstance(error, CleanCancelled):
            self.win.set_status("Cancelled. Nothing was changed.")
        else:
            if isinstance(error, output.OutputFolderError):
                text = "No copy was made: the folder of this file can't be written. Copy the PDF to another folder and check it there."
            else:
                text = result if isinstance(result, str) else c.failure(getattr(error, "code", None), True)
            self._set_banner(c.verdict(self.checked.answer), tr(text))
            self.banner.setText("⚠ " + self.banner.text().removeprefix("⚠ ")); self.banner.setProperty("level", "warning")
            self.banner.style().unpolish(self.banner); self.banner.style().polish(self.banner)
        (self.tree if self._items else self.chooseBtn).setFocus()

    def back_to_findings(self) -> None:
        self.copy = self.folder = None
        self.win.set_status("Ready")
        self._show_findings()
        self._select_finding(self._at)

    def save(self) -> None:
        copy, src = self.copy, self.checked
        if copy is None or src is None or self.win.busy:
            return
        folder = self.folder or src.path.parent
        self._run("saving", lambda _stop: runner.write_new(copy.data, folder, copy_stem(src.path), ".pdf", src.zone), self._save_done)

    def _save_done(self, result, error) -> None:
        if result is None:
            self.win._closing = False                  # the only copy is in memory: a window that is closing stays
            self.folder = self.folder or self.checked.path.parent
            self._show_state("ready")
            self.show_page(self.page)
            self.win.set_status(self._save_failed(error))
            self.folderBtn.setFocus()
            return
        self.saved, numbered, marked = result
        self._set_banner(c.copy_verdict(self.copy.state), trf("Saved %1.", c.one_line(self.saved.name)))
        self._show_state("saved")
        self._fill(self.copy.groups)
        self._say_saved(numbered, marked)
        self.primaryBtn.setFocus()

    @staticmethod
    def _save_failed(error) -> str:
        if getattr(error, "code", None) == errors.COPY_UNCHECKED:
            text = trf("%1 was written but could not be read back, so it was not checked. Delete it and save again.", c.one_line(error.path.name))
        else:
            text = tr("The copy couldn't be saved. Choose another folder.")
        for left in getattr(error, "cleanup_problems", []):
            if left.outcome == output.LEFT:
                text = i18n.join([text, trf("An unfinished file may be left: %1", c.one_line(str(left.path), c.TIP))])
        return text

    def _say_saved(self, numbered: bool, marked: bool) -> None:
        said = [tr("The name was taken, so a number was added.")] if numbered else []
        if not marked:
            said.append(tr("The \"from the internet\" mark can't be kept on this drive."))
        self.win.set_status(i18n.join(said) or "Ready")

    def choose_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, tr("Choose folder"))
        if d:
            self.folder = Path(d)
            self.save_checked_text() if self._is_text() else self.save()

    def show_in_folder(self) -> None:
        if self.saved is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.saved.parent)))
