"""One page (Clean metadata, Encrypt, Shred) with its own file list.
"""
from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPalette
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QFileDialog, QGroupBox, QHBoxLayout, QHeaderView, QMenu,
                               QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QMessageBox, QPushButton,
                               QGridLayout, QRadioButton, QScrollArea, QSizePolicy, QStackedWidget, QStyledItemDelegate, QStyleOptionViewItem,
                               QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from .. import creds, i18n, key_model as K, output, settings, stages, steps, storage, tokens
from .. import ui_model as m
from ..i18n import dyn, tr, trf
from .keypanel import KeyPanel
from .clipboard import SecretFieldGuard, guard
from .passgen import PasswordGeneratorDialog
from .widgets import PercentBar, QLabel, SelectAllHeader, StatusDelegate, safe_tip, DisclosureRow, EmptyCard, IsolationQuestion, OptionCard, Reveal, WrapCheckBox, _Table, _announce, high_contrast_active, link_button, status_icon, status_item

_EMPTY = {
    "clean": ("Add files to clean", "Drop files here.\n"
                                    "Images, PDF, Office/ODF documents, audio and ZIP are supported.\n"
                                    "Cleaned copies are saved next to the originals."),
    "encrypt": ("Add files or folders to encrypt", "Drop anything here."),
    "shred": ("Add files or folders to shred", "Items are overwritten and deleted. This can't be undone."),
}


class _Row:
    def __init__(self, path: Path):
        self.path = path
        self.key = m.path_key(path)
        self.facts = m.Facts(path)
        self.busy = False
        self.info = m.RowInfo("Checking...", "", False)   # shown through dyn()


class StageBox(QWidget):
    """Title and a read-only list of steps (text on every line, icon beside it). Not a tab stop; hidden when empty."""

    def __init__(self):
        super().__init__()
        v = QVBoxLayout(self); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(2)
        self.title = QLabel(""); self.title.setObjectName("stageTitle")
        self.list = QListWidget(); self.list.setObjectName("stageList")
        self.list.setFocusPolicy(Qt.NoFocus); self.list.setSelectionMode(QAbstractItemView.NoSelection)
        self.list.setFrameShape(QListWidget.NoFrame); self.list.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        v.addWidget(self.title); v.addWidget(self.list)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        self.suppressed = False        # a short window leaves the list out so the table keeps its rows
        self.setVisible(False)

    def set_suppressed(self, on: bool) -> None:
        self.suppressed = on
        self.setVisible(self.list.count() > 0 and not on)

    @staticmethod
    def _colon() -> str:
        c = tr(":")     # full-width in Chinese (no space after it), ": " in English
        return c if c != ":" else ": "

    def fill(self, name: str, lines: list, theme: str) -> None:
        self.list.clear()
        self.setVisible(bool(lines) and not self.suppressed)
        if not lines:
            return
        for ln in lines:
            it = QListWidgetItem(dyn(ln.label) + (self._colon() + dyn(ln.word) if ln.word else ""))
            it.setFlags(Qt.ItemIsEnabled)
            if ln.kind:
                it.setIcon(status_icon(ln.kind, 16, theme))
            self.list.addItem(it)
        title = trf("Steps for %1", name)
        self.title.setText(title); self.list.setAccessibleName(title)
        self.list.setFixedHeight(sum(self.list.sizeHintForRow(i) for i in range(len(lines))) + 4)
        self.list.setMinimumWidth(max(self.list.sizeHintForColumn(0) + 12, self.title.sizeHint().width()))


class _FitScroll(QScrollArea):
    """Scroll area that asks for the height of its content (so the options take what they need) and gives it up
    down to a small minimum when the page is short; only then does it scroll."""
    _MIN_H = 72

    def __init__(self, content: QWidget):
        super().__init__()
        self.setWidgetResizable(True); self.setFrameShape(QScrollArea.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); self.setWidget(content)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)      # the gutter is there with or without a scroll range
        self.setFocusPolicy(Qt.NoFocus)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        content.installEventFilter(self)

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.LayoutRequest:
            self.updateGeometry()
        return super().eventFilter(obj, ev)

    def sizeHint(self) -> QSize:
        w, lay = self.widget(), self.widget().layout()
        width = max(self.viewport().width(), 200)
        h = lay.totalHeightForWidth(width) if lay.hasHeightForWidth() else w.sizeHint().height()
        return QSize(super().sizeHint().width(), h + 2 * self.frameWidth())

    def minimumSizeHint(self) -> QSize:
        return QSize(0, self._MIN_H)


class _NameDelegate(QStyledItemDelegate):
    """One line, cut in the middle (the full name is the tooltip), even in a table that wraps its other cells."""

    def initStyleOption(self, option, index) -> None:
        super().initStyleOption(option, index)
        option.features &= ~QStyleOptionViewItem.WrapText
        option.textElideMode = Qt.ElideMiddle


if TYPE_CHECKING:
    from .window import MainWindow


# ------------------------------------------------------------------ one page
class TabPage(QWidget):
    pageStateChanged = Signal()
    _VIEW_SHORT_H = 108      # header and two rows: the Encrypt list in a short window

    def __init__(self, tab: str, win: "MainWindow"):
        super().__init__()
        self.tab, self.win = tab, win
        self.rows: list[_Row] = []
        self.mode = "list"                      # "list" | "running" | "results"
        self._run_rows: list[_Row] = []
        self._results: list[tuple[m.ResultRow, object]] = []
        self._run_ticked: frozenset = frozenset()      # the ticks of the last started run: its views read only these
        self._run_opts: steps.StepOptions | None = None
        self._run_verify = True
        # Encrypt page: files handed over from the Clean results. copies: path key -> SHA-256 of the copy as saved. An
        # entry lives while its row is listed (not until a run): a kept copy must never turn into an ordinary original.
        self.copies: dict[str, str] = {}
        self.uncleaned: set[str] = set()
        self._offer: tuple[list[tuple[Path, str]], list[Path]] = ([], [])     # Clean page: what the results card hands over
        self.setObjectName(f"page_{tab}")
        outer = QVBoxLayout(self)

        # --- body: everything that is disabled while a run is active
        title, scope = m.TITLES[tab]
        self.pageTitle = QLabel(dyn(title)); self.pageTitle.setObjectName("pageTitle")
        self.pageScope = QLabel(dyn(scope)); self.pageScope.setObjectName("pageScope")
        self.titleRow = QHBoxLayout(); self.titleRow.setContentsMargins(0, 0, tokens.SCROLLBAR_W, 0)     # the Encrypt / Decrypt switch sits beside the title
        self.titleRow.addWidget(self.pageTitle); self.titleRow.addStretch(1)
        outer.addLayout(self.titleRow); outer.addWidget(self.pageScope)
        self.pageScope.setVisible(bool(scope))
        # body: toolbar and file table keep their height; only the options below them scroll
        # The options scroll bar always has its own gutter on the right (empty while nothing scrolls), and the toolbar and the file
        # table keep the same gutter, so every right edge on the page lines up and nothing jumps when the bar appears.
        self.body = QWidget(); body_lay = self._body_lay = QVBoxLayout(self.body); body_lay.setContentsMargins(0, 0, 0, 0)
        self.listPane = QWidget(); bl = QVBoxLayout(self.listPane); bl.setContentsMargins(0, 0, tokens.SCROLLBAR_W, 0)
        body_lay.addWidget(self.listPane, 100)
        tools = QHBoxLayout()
        self.addFilesBtn = QPushButton(tr("&Add files...")); self.addFilesBtn.setAccessibleName(tr("Add files"))
        self.addFolderBtn = QPushButton(tr("Add &folder...")); self.addFolderBtn.setAccessibleName(tr("Add folder"))
        self.clearBtn = QPushButton(tr("Clear list")); self.clearBtn.setAccessibleName(tr("Clear list"))
        self.removeSelectedBtn = QPushButton(tr("Remove selected"))
        self.removeSelectedBtn.setAccessibleName(tr("Remove selected")); self.removeSelectedBtn.setEnabled(False)
        for b in (self.addFilesBtn, self.addFolderBtn, self.removeSelectedBtn, self.clearBtn):
            b.setMinimumHeight(32)
        self.addFilesBtn.setToolTip(tr("Add files (Ctrl+O)"))
        tools.addWidget(self.addFilesBtn); tools.addWidget(self.addFolderBtn); tools.addStretch(1)
        tools.addWidget(self.removeSelectedBtn); tools.addWidget(self.clearBtn)
        bl.addLayout(tools)
        # Encrypt page: explicit Encrypt / Decrypt switch ("encrypt" | "decrypt"); a list of only .age files switches itself
        self.cryptMode = "encrypt"
        self.modeBox = QWidget(); mbl = QHBoxLayout(self.modeBox); mbl.setContentsMargins(0, 0, 0, 0)
        self.modeEncBtn = QRadioButton(tr("Encrypt")); self.modeDecBtn = QRadioButton(tr("Decrypt"))
        mbl.setSpacing(tokens.SPACE[1])
        for b, nm in ((self.modeEncBtn, "Encrypt files"), (self.modeDecBtn, "Decrypt .age files")):
            b.setCheckable(True); b.setAutoExclusive(True); b.setAccessibleName(tr(nm))
            b.setProperty("segment", True); b.setMinimumHeight(tokens.TARGET["button_h"])
            mbl.addWidget(b)
        mbl.addStretch(1)
        self.modeEncBtn.setChecked(True)
        self.modeBox.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)     # spare height must not widen this row
        self.titleRow.addWidget(self.modeBox)
        self.toEncryptBtn = link_button(QPushButton(tr("Switch to Encrypt")))      # Decrypt mode, nothing in the list is an .age file
        self.toEncryptBtn.setAccessibleName(tr("Switch to Encrypt"))
        self.toEncryptBtn.clicked.connect(lambda: self.set_crypt_mode("encrypt"))
        bl.addWidget(self.toEncryptBtn, 0, Qt.AlignLeft); self.toEncryptBtn.setVisible(False)
        self.toDecryptBtn = link_button(QPushButton(tr("Switch to Decrypt")))      # Encrypt mode, only .age files in the list
        self.toDecryptBtn.setAccessibleName(tr("Switch to Decrypt"))
        self.toDecryptBtn.clicked.connect(lambda: self.set_crypt_mode("decrypt"))
        bl.addWidget(self.toDecryptBtn, 0, Qt.AlignLeft); self.toDecryptBtn.setVisible(False)
        self.toCheckBtn = link_button(QPushButton(tr("Hidden text is not checked here. Open the Check page")))      # Clean page, a PDF is listed
        self.toCheckBtn.setAccessibleName(self.toCheckBtn.text())
        self.toCheckBtn.clicked.connect(lambda: self.win.set_tab("check"))
        bl.addWidget(self.toCheckBtn, 0, Qt.AlignLeft); self.toCheckBtn.setVisible(False)
        self.modeBox.setVisible(tab == "encrypt")     # after it has a parent: before, it is a window of its own
        self.modeEncBtn.clicked.connect(lambda: self.set_crypt_mode("encrypt"))
        self.modeDecBtn.clicked.connect(lambda: self.set_crypt_mode("decrypt"))
        if tab == "clean":
            self.addFolderBtn.setEnabled(False)
            self.addFolderBtn.setToolTip(tr("Folders can't be cleaned yet."))
        else:
            self.addFolderBtn.setToolTip(tr("Add folder (Ctrl+Shift+O)"))

        self.view = QStackedWidget()
        self.dropCue = QLabel(""); self.dropCue.setObjectName("dropCue"); self.dropCue.setAlignment(Qt.AlignCenter)
        self.dropCue.setVisible(False)
        head, sub = _EMPTY[tab]
        head, sub = tr(head), tr(sub)
        self.emptyState = EmptyCard()
        self.emptyState.set_texts(head, sub)
        if high_contrast_active():
            self.emptyState.setStyleSheet(self._EMPTY_CSS)   # the token sheet is not applied: palette colours only
        self.dropActive = False; self.dropState = ""
        self.emptyView = QWidget(); ev = QVBoxLayout(self.emptyView); ev.setContentsMargins(0, 0, 0, 0)
        ev.addWidget(self.emptyState, 1)
        # while the list is empty these two replace the toolbar buttons (the toolbar is hidden) and are the keyboard stops
        self.emptyAddBtn, self.emptyFolderBtn = self.emptyState.addBtn, self.emptyState.folderBtn
        self.emptyFolderBtn.setVisible(tab != "clean")        # shown only where it can be used
        self.fileTable = _Table(0, 5)
        self.fileTable.setObjectName("fileTable")
        self.fileTable.setHorizontalHeader(SelectAllHeader(self.fileTable, StatusDelegate.ROLE))
        self.fileTable.setHorizontalHeaderLabels([tr(x) for x in ("Status", "Name", "Type", "Size", "Note")])
        self.fileTable.setAccessibleName(tr("Files in this list: status, name, type, size, note"))
        self._style_table(self.fileTable); self.fileTable.setItemDelegateForColumn(0, StatusDelegate(self.fileTable))
        self.fileTable.horizontalHeader().connect_selection()
        results = QWidget(); rl = QVBoxLayout(results); rl.setContentsMargins(0, 0, 0, 0)
        self.resultTable = _Table(0, 4)
        self.resultTable.setHorizontalHeaderLabels([tr(x) for x in ("Status", "Name", "Result", "Size")])
        self.resultTable.setAccessibleName(tr("Results: status, name, result, size"))
        self._style_table(self.resultTable)
        self.resultTable.setWordWrap(True)
        rh = self.resultTable.horizontalHeader()
        rh.setStretchLastSection(False)
        for c, mode in ((0, QHeaderView.Fixed), (1, QHeaderView.Interactive), (2, QHeaderView.Stretch), (3, QHeaderView.Fixed)):
            rh.setSectionResizeMode(c, mode)
        self.resultTable.setColumnWidth(0, 164); self.resultTable.setColumnWidth(1, 200); self.resultTable.setColumnWidth(3, 80)
        self.resultTable.setItemDelegateForColumn(1, _NameDelegate(self.resultTable)); self.resultTable.setItemDelegateForColumn(0, StatusDelegate(self.resultTable))
        self._fitting = False
        rh.sectionResized.connect(self._fit_result_rows)
        self.detailPane = QPlainTextEdit(); self.detailPane.setReadOnly(True); self.detailPane.setMaximumHeight(110)
        self.detailPane.setAccessibleName(tr("Details of the selected result"))
        self.summaryLabel = QLabel(""); self.summaryLabel.setWordWrap(True)
        self.summaryLabel.setAccessibleName(tr("Summary of the run"))
        self.showTechCheck = QCheckBox(tr("Show technical details")); self.showTechCheck.setAccessibleName(tr("Show technical details"))
        self.resultBanner = QLabel(""); self.resultBanner.setWordWrap(True); self.resultBanner.setProperty("level", "")
        self.resultBanner.setAccessibleName(tr("Result of the run"))
        rb = QHBoxLayout()
        self.showFolderBtn = QPushButton(tr("Show in folder")); self.copyBtn = QPushButton(tr("Copy results"))
        self.retryBtn = QPushButton(tr("Retry failed files...")); self.retryBtn.setVisible(False)
        rb.addWidget(self.showTechCheck); rb.addStretch(1); rb.addWidget(self.retryBtn)
        rb.addWidget(self.showFolderBtn); rb.addWidget(self.copyBtn)
        rl.insertWidget(0, self.resultBanner)
        self.nextCard = OptionCard(); self.nextCard.setVisible(False)
        self.nextCard.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)     # the table gives way, not the card
        rl.insertWidget(1, self.nextCard)
        head = QWidget(); nl = QHBoxLayout(head); nl.setContentsMargins(0, 0, 0, 0)
        self.nextBody = QLabel(""); self.nextBody.setWordWrap(True)
        self.encryptCopiesBtn = QPushButton(tr("Encrypt copies..."))
        nl.addWidget(self.nextBody, 1); nl.addWidget(self.encryptCopiesBtn)
        self.includeUncleanCheck = WrapCheckBox(tr("Include files that can't be cleaned"))
        self.nextUncleanHint = QLabel("⚠ " + tr("Warning: their metadata stays inside the encrypted files."))
        self.nextUncleanHint.setObjectName("uncleanHint"); self.nextUncleanHint.setWordWrap(True)
        self.nextTimeLabel = QLabel(tr("Next time, use \"Clean and encrypt...\" to save no unencrypted copy."))
        self.nextTimeLabel.setWordWrap(True)
        for w in (head, self.includeUncleanCheck, self.nextUncleanHint, self.nextTimeLabel):
            self.nextCard.add_row(w)
        self.resultBanner.setObjectName("resultBanner")
        self.runStages, self.resultStages = StageBox(), StageBox()      # while running / beside the details of a result
        detail_row = QHBoxLayout(); detail_row.addWidget(self.detailPane, 1); detail_row.addWidget(self.resultStages)
        rl.addWidget(self.resultTable, 1)
        rl.addLayout(rb); rl.addLayout(detail_row); rl.addWidget(self.summaryLabel)
        self.view.addWidget(self.emptyView); self.view.addWidget(self.fileTable); self.view.addWidget(results)
        self.view.setMinimumHeight(self._VIEW_MIN_H)
        bl.addWidget(self.dropCue)
        bl.addWidget(self.view, 100)       # takes the spare height; the options keep their own height first
        opts_pane = QWidget(); bl = QVBoxLayout(opts_pane); bl.setContentsMargins(0, 0, 0, 0)   # options and passphrase scroll

        self.noteLabel = QLabel(dyn(m.CLEAN_LIMITS if tab == "clean" else m.SHRED_LINE + " " + m.TRAILER if tab == "shred" else ""))
        self.noteLabel.setWordWrap(True); bl.addWidget(self.noteLabel)
        self.reencodeHint = QLabel(dyn(m.DEFAULT_REENCODE)); self.reencodeHint.setObjectName("reencodeHint")
        self.reencodeHint.setWordWrap(True); self.reencodeHint.setVisible(False)       # a state of the format card, not a warning
        self.aboutShredLink = QPushButton(dyn(m.ABOUT_LINK)); self.aboutShredLink.setFlat(True)
        link_button(self.aboutShredLink)
        self.aboutShredLink.setAccessibleName(dyn(m.ABOUT_LINK))
        self.aboutShredLink.clicked.connect(lambda: self.win.show_about_shredding())
        bl.addWidget(self.aboutShredLink, 0, Qt.AlignLeft)
        self.aboutShredLink.setVisible(tab == "shred")

        # --- pipeline options (off by default): the steps always run in this order: clean, encrypt, trial decrypt, shred.
        # Clean page: "Encrypt the cleaned copies" with its children under it; Encrypt page: "Shred the originals..." in
        # the same group. Whether an option counts is decided by ui_model.option_view, never by widget visibility:
        # an option that is not shown or not enabled is un-ticked and ignored.
        self.nextStepsGroup = self._group(tr("After encrypting"), "nextStepsGroup")
        self.shredAfterCheck = WrapCheckBox(tr("Shred the originals after a verified encryption"))
        self.shredCopiesCheck = WrapCheckBox(tr("Shred the cleaned copies after a verified encryption"))
        self.shredAfterReason = QLabel(""); self.shredAfterReason.setObjectName("shredAfterReason")
        self.shredAfterReason.setWordWrap(True)
        for w in (self.shredAfterCheck, self.shredCopiesCheck):
            w.setAccessibleName(w.text())
        ng = self.nextStepsGroup.layout()      # filled on the Encrypt page only

        # --- options (not shown or not enabled means un-ticked, so they never stay active invisibly)
        self.moreOptionsRow = DisclosureRow(tr("Format settings"))
        self.keepOrientCheck = WrapCheckBox(tr("JPEG: keep the rotation tag"))
        self.keepOrientCheck.setDescription(tr("Other Exif data is still removed."))
        self.keepIccCheck = WrapCheckBox(tr("Keep the colour profile"))
        self.keepQualityCheck = WrapCheckBox(tr("JPEG and WebP: keep the image data as it is"))
        self.keepQualityCheck.setDescription(tr("No re-encoding. Hidden bytes may stay."))
        self.chroma420Check = WrapCheckBox(tr("JPEG: reduce colour detail (smaller files)"))
        self.keepQualityHint = QLabel("⚠ " + tr("Warning: hidden bytes and compression tables in the image data can stay."))
        self.keepQualityHint.setObjectName("keepQualityHint")
        self._keep_quality_help = tr("The picture itself is not touched, but the image data is copied as it is. It can "
                                     "still hold leftover pixels beyond the image edge (for example from cropping), "
                                     "compression tables that can identify the camera or program, and extra bytes "
                                     "inside the image data. Data hidden in the pixels themselves stays too.")
        self.keepQualityMore = link_button(QPushButton(tr("Learn more")), indent=True)
        self.keepQualityMore.setToolTip(self._keep_quality_help)
        self.keepQualityMore.clicked.connect(
            lambda: QMessageBox.information(self, tr("Learn more"), self._keep_quality_help))
        # archive parts that can't be cleaned: three outcomes, one choice (stop is the default; it is the state with no flag set)
        self.partsLabel = QLabel(tr("When a part can't be cleaned")); self.partsLabel.setObjectName("fieldLabel")
        self.abortPartsRadio = QRadioButton(tr("Don't clean the archive"))
        self.omitPartsCheck = QRadioButton(tr("Leave the part out of the copy"))
        self.keepPartsCheck = QRadioButton(tr("Copy the part as it is"))
        self.partsGroup = QButtonGroup(self)      # one tab stop and the arrow keys, like any radio group
        for r in (self.abortPartsRadio, self.omitPartsCheck, self.keepPartsCheck):
            self.partsGroup.addButton(r)
            r.setMinimumHeight(tokens.TARGET["radio_h"]); r.setAccessibleDescription(self.partsLabel.text())
        self.abortPartsRadio.setChecked(True)
        self.keepPartsHint = QLabel("⚠ " + tr("Warning: parts that can't be cleaned are copied as they are and may still "
                                              "hold personal metadata."))
        self.omitPartsHint = QLabel("⚠ " + tr("Warning: the cleaned copy won't contain the parts that can't be cleaned."))
        self.keepPartsHint.setObjectName("keepPartsHint")
        self.omitPartsHint.setObjectName("keepPartsHint")        # the same warning box
        for hint in (self.keepPartsHint, self.omitPartsHint, self.keepQualityHint):
            hint.setWordWrap(True)
        self.chroma420Check.setToolTip(tr("By default, full colour detail is kept if the original had it. This option "
                                          "saves less colour detail instead; files get smaller and thin coloured lines "
                                          "may blur."))
        for w in (self.shredCopiesCheck, self.shredAfterCheck, self.shredAfterReason):
            ng.addWidget(w)
        # "Format settings": one row that opens the settings of the listed formats. Closing it changes nothing: what is
        # set stays set, the header says so, and a risky setting keeps its Warning on view.
        self.moreCard = OptionCard(); self.moreCard.setVisible(False)
        bl.addWidget(self.moreCard)
        head = QWidget(); hl = QVBoxLayout(head); hl.setContentsMargins(0, 0, 0, 0); hl.setSpacing(tokens.SPACE[1])
        self.formatSummaryLabel = QLabel(""); self.formatSummaryLabel.setObjectName("formatSummaryLabel")
        self.formatWarnLabel = QLabel(""); self.formatWarnLabel.setObjectName("warningNote")
        for w in (self.formatSummaryLabel, self.formatWarnLabel):
            w.setWordWrap(True)
        for w in (self.moreOptionsRow, self.formatSummaryLabel, self.reencodeHint, self.formatWarnLabel):
            hl.addWidget(w)
        self.formatHead = head
        self.moreCard.add_row(head)
        self.imagesHead = QLabel(""); self.imagesHead.setObjectName("fieldLabel")
        self.partsHead = QLabel(""); self.partsHead.setObjectName("fieldLabel")
        self.moreChildren, mcl = self._child_box()
        self.moreCard.add_row(self.moreChildren)
        for w in (self.imagesHead, self.keepQualityCheck, self.keepQualityHint, self.keepQualityMore, self.keepOrientCheck,
                  self.chroma420Check, self.keepIccCheck, self.partsHead, self.partsLabel, self.abortPartsRadio, self.omitPartsCheck,
                  self.keepPartsCheck, self.keepPartsHint, self.omitPartsHint):
            mcl.addWidget(w)
        for w in (self.moreOptionsRow, self.keepQualityCheck, self.keepOrientCheck, self.chroma420Check,
                  self.keepIccCheck, self.abortPartsRadio, self.omitPartsCheck, self.keepPartsCheck):
            w.setAccessibleName(w.text().replace("&", ""))
        # option name (ui_model.option_view) -> widget; update_controls sets shown/enabled from the view
        self._opt = {"shred_after": self.shredAfterCheck,
                     "shred_copies": self.shredCopiesCheck,
                     "keep_quality": self.keepQualityCheck,
                     "keep_orient": self.keepOrientCheck, "chroma420": self.chroma420Check,
                     "keep_icc": self.keepIccCheck, "omit_parts": self.omitPartsCheck,
                     "keep_parts": self.keepPartsCheck}
        self._opt_notes = {"keep_quality_hint": self.keepQualityHint, "keep_quality_more": self.keepQualityMore,
                           "keep_parts_hint": self.keepPartsHint,
                           "shred_after_reason": self.shredAfterReason, "reencode_hint": self.reencodeHint}
        for w in (*self._opt.values(), *self._opt_notes.values(), self.moreChildren, self.partsLabel, self.abortPartsRadio,
                  self.omitPartsHint):
            w.setVisible(False)
        self.formatHead.setVisible(False)
        bl.insertWidget(bl.indexOf(self.moreCard), self.nextStepsGroup)
        self.nextStepsGroup.setVisible(tab != "shred")

        # --- optional output folder (off by default; results otherwise go next to the originals)
        self.outCheck = WrapCheckBox(tr("Save results in another folder")); self.outCheck.setAccessibleName(tr("Save results in another folder"))
        self.outEdit = QLineEdit(); self.outEdit.setPlaceholderText(tr("Folder for the results"))
        self.outEdit.setAccessibleName(tr("Output folder"))
        self.outBtn = QPushButton(tr("Choose folder...")); self.outBtn.setAccessibleName(tr("Choose output folder"))
        self.outBox = QWidget(); ol = QHBoxLayout(self.outBox); ol.setContentsMargins(0, 0, 0, 0)
        ol.addWidget(self.outEdit, 1); ol.addWidget(self.outBtn)
        self.outChildren, ocl = self._child_box()       # the folder row and its note hang under the check box
        self.outNoteLabel = QLabel(""); self.outNoteLabel.setWordWrap(True)
        self.outNoteLabel.setAccessibleName(tr("Output folder note"))
        self._out_problem: str | None = None
        self._out_note_cache: dict[str, str] = {}
        self._opt["out"] = self.outCheck
        if tab == "encrypt":
            self._opt["own_key"] = None       # set when the credentials group is built
        self.outCard = OptionCard(); self.outCard.setVisible(False)
        bl.addWidget(self.outCard)
        self.outCard.add_row(self.outCheck); self.outCard.add_row(self.outChildren)
        for w in (self.outBox, self.outNoteLabel):
            ocl.addWidget(w)
        for w in (self.outCheck, self.outChildren, self.outBox, self.outNoteLabel):
            w.setVisible(False)

        # --- passphrase block
        self.pwBlock = QWidget(); pl = QVBoxLayout(self.pwBlock); pl.setContentsMargins(0, 0, 0, 0)
        pwLabel = QLabel(tr("Password")); pwLabel.setObjectName("fieldLabel")
        lrow = QHBoxLayout(); lrow.setContentsMargins(0, 0, 0, 0)      # the button sits in the label row: both fields keep the same width
        lrow.addWidget(pwLabel, 1)
        self.pwCol = QWidget(); pcl = QVBoxLayout(self.pwCol); pcl.setContentsMargins(0, 0, 0, 0)    # left column: password
        pcl.addLayout(lrow)
        prow = QHBoxLayout()
        self.pwEdit = QLineEdit(); self.pwEdit.setEchoMode(QLineEdit.Password)
        self.pwEdit.setAccessibleName(tr("Password"))
        prow.addWidget(self.pwEdit, 1)
        self.pwGenerateBtn = QPushButton(tr("&Generate...")); self.pwGenerateBtn.setObjectName("pwGenerateBtn")
        self.pwGenerateBtn.setAccessibleName(tr("Generate a password"))
        self.pwGenerateBtn.setToolTip(tr("Generate a password (Alt+G)"))
        self._generated, self._generated_bits = "", 0
        lrow.addWidget(self.pwGenerateBtn)
        pcl.addLayout(prow)
        self.strengthLabel = QLabel("")
        self.pwWarnLabel = QLabel(""); self.pwWarnLabel.setAccessibleName(tr("Password warning"))
        self.pwWarnLabel.setObjectName("statusWarning")
        self.strengthLabel.setAccessibleName(tr("Password length"))
        self.pwGeneratedLabel = QLabel(""); self.pwGeneratedLabel.setAccessibleName(tr("Password randomness"))
        _bits_tip = tr("Each extra bit doubles the guesses needed. Assumes the attacker knows how Shiva makes passwords.")
        self.pwGeneratedLabel.setToolTip(_bits_tip); self.pwGeneratedLabel.setAccessibleDescription(_bits_tip)
        self.pwGeneratedLabel.setVisible(False)
        pcl.addWidget(self.strengthLabel); pcl.addWidget(self.pwGeneratedLabel); pcl.addWidget(self.pwWarnLabel)
        pcl.addStretch(1)
        self.confirmBox = QWidget(); cl = QVBoxLayout(self.confirmBox); cl.setContentsMargins(0, 0, 0, 0)    # right column: repeat
        repeatLabel = QLabel(tr("Repeat password")); repeatLabel.setObjectName("fieldLabel")
        repeatLabel.setMinimumHeight(self.pwGenerateBtn.sizeHint().height())     # same label row height: the two fields line up
        cl.addWidget(repeatLabel)
        self.pwConfirmEdit = QLineEdit(); self.pwConfirmEdit.setEchoMode(QLineEdit.Password)
        self.pwConfirmEdit.setAccessibleName(tr("Repeat password"))
        self.pwReveal = Reveal([self.pwEdit, self.pwConfirmEdit])     # the eye in both fields shows or hides both
        self.matchLabel = QLabel(""); self.matchLabel.setAccessibleName(tr("Password match"))
        self.lostPwNotice = QLabel(dyn(m.LOST_PW)); self.lostPwNotice.setWordWrap(True)
        for w in (self.pwConfirmEdit, self.matchLabel):
            cl.addWidget(w)
        cl.addStretch(1)
        # side by side, so the repeat field needs no scrolling in a short window; the lost-password line spans both
        self.pwGrid = QGridLayout(); self.pwGrid.setContentsMargins(0, 0, 0, 0)
        self.pwGrid.setHorizontalSpacing(tokens.SPACE[3])
        self.pwGrid.addWidget(self.pwCol, 0, 0); self.pwGrid.addWidget(self.confirmBox, 0, 1)
        self.pwGrid.setColumnStretch(0, 1); self.pwGrid.setColumnStretch(1, 1)
        pl.addLayout(self.pwGrid); pl.addWidget(self.lostPwNotice)
        pl.addStretch(1)        # beside the taller key panel this block is stretched: the spare height goes below, not between rows
        self.pwBlock.setVisible(False)
        if tab == "encrypt":
            self._build_credentials(bl)
        else:
            bl.insertWidget(bl.indexOf(self.moreCard), self.pwBlock)     # the required input comes before the optional ones
        if tab == "clean":
            bl.addWidget(self.noteLabel)     # what cleaning does not do reads last, under the settings
        bl.addStretch(1)       # spare height goes below the options, not into the check boxes
        # the options and the passphrase scroll only when the page is too short for them; hidden while a run or its
        # results show (what an option does comes from ui_model.option_view, never from this container's visibility)
        self.optionsScroll = _FitScroll(opts_pane)
        self.body.layout().addWidget(self.optionsScroll, 0)
        self._body_lay.addStretch(0)          # takes the spare height while a short list is capped (see _cap_view)
        outer.addWidget(self.body, 1)

        # --- reason line, progress, buttons
        self.reasonLabel = QLabel(""); self.reasonLabel.setWordWrap(True)
        self.reasonLabel.setAccessibleName(tr("Why the button is disabled"))
        self.readyLabel = QLabel(""); self.readyLabel.setWordWrap(True); self.readyLabel.setVisible(False)
        self.progressLabel = QLabel(""); self.progressWrap = PercentBar(); self.progressBar = self.progressWrap.bar
        # the percent sits in a pill at the filled edge (PercentBar); progressLabel carries N/M
        self.progressLabel.setVisible(False); self.progressWrap.setVisible(False)
        self.primaryBtn = QPushButton(""); self.primaryBtn.setMinimumHeight(32); self.primaryBtn.setMinimumWidth(160)
        self.primaryBtn.setProperty("primary", True)
        self.primaryBtn.setToolTip(tr("Shortcut: Ctrl+Enter"))
        # Clean page: the arrow beside the main button holds the one-pass path
        self.moreCleanBtn = QPushButton(tr("▾ Also encrypt")); self.moreCleanBtn.setMinimumHeight(32)
        self.moreCleanBtn.setAccessibleName(tr("Clean and encrypt (menu)")); self.moreCleanBtn.setToolTip(tr("Clean and encrypt (menu)"))
        self.moreCleanBtn.setVisible(False)
        self.cleanMenu = QMenu(self)
        self.cleanEncryptAction = self.cleanMenu.addAction(tr("Clean and encrypt..."))
        self.cancelBtn = QPushButton(tr("&Cancel")); self.cancelBtn.setMinimumHeight(32); self.cancelBtn.setMinimumWidth(160)
        self.cancelBtn.setVisible(False)
        self.cancelBtn.setAccessibleName(tr("Cancel the run"))
        # read-only list of the steps of one item (two or more steps only); not a tab stop
        outer.addWidget(self.runStages)
        outer.addWidget(self.progressLabel); outer.addWidget(self.progressWrap)
        self.isolationQuestion = IsolationQuestion("Clean without isolation")      # outside the part that scrolls
        self.isolationQuestion.setVisible(False); self._asked_for: frozenset = frozenset()
        self.isolationQuestion.layout().setContentsMargins(0, 0, tokens.SCROLLBAR_W, 0)
        outer.addWidget(self.isolationQuestion)
        self.statusSlot = QVBoxLayout(); self.statusSlot.setContentsMargins(0, 0, 0, 0)    # the window's status line sits here while this page shows
        outer.addLayout(self.statusSlot)
        brow = QHBoxLayout(); brow.setContentsMargins(0, 0, tokens.SCROLLBAR_W, 0); brow.addWidget(self.reasonLabel, 1)     # same right edge as the table
        brow.addWidget(self.readyLabel, 1)
        brow.addStretch(0)        # with no reason the buttons stay at the right instead of filling the row
        brow.addWidget(self.primaryBtn); brow.addWidget(self.moreCleanBtn); brow.addWidget(self.cancelBtn)
        outer.addLayout(brow)
        self.moreCleanBtn.setVisible(tab == "clean")      # it has a parent now

        order = [self.addFilesBtn, self.addFolderBtn, self.removeSelectedBtn, self.clearBtn, self.emptyAddBtn, self.emptyFolderBtn, self.modeEncBtn, self.modeDecBtn, self.toEncryptBtn, self.toDecryptBtn, self.toCheckBtn,
                 self.fileTable, self.encryptCopiesBtn, self.includeUncleanCheck, self.resultTable, self.showTechCheck, self.retryBtn, self.showFolderBtn, self.copyBtn, self.detailPane,
                 self.aboutShredLink,
                 self.shredCopiesCheck, self.shredAfterCheck, self.pwGenerateBtn, self.pwEdit, self.pwConfirmEdit, self.moreOptionsRow,
                 self.keepQualityCheck, self.keepQualityMore, self.keepOrientCheck,
                 self.chroma420Check, self.keepIccCheck, self.abortPartsRadio, self.omitPartsCheck, self.keepPartsCheck, self.outCheck, self.outEdit, self.outBtn,
                 self.isolationQuestion.more, self.isolationQuestion.box, self.primaryBtn, self.moreCleanBtn, self.cancelBtn]
        if tab == "encrypt":        # the credentials come before the optional steps
            moved = (self.pwGenerateBtn, self.pwEdit, self.pwConfirmEdit)
            order = [w for w in order if w not in moved]
            i = order.index(self.shredCopiesCheck)
            order[i:i] = [self.credPasswordRadio, self.credKeysRadio, *moved, *self.keyPanel.tab_widgets()]
        for a, b in zip(order, order[1:]):
            QWidget.setTabOrder(a, b)

        self.addFilesBtn.clicked.connect(self.win.pick_files)
        self.emptyAddBtn.clicked.connect(self.win.pick_files)
        self.emptyFolderBtn.clicked.connect(self.win.pick_folder)
        self.addFolderBtn.clicked.connect(self.win.pick_folder)
        self.clearBtn.clicked.connect(self.clear_list)
        self.removeSelectedBtn.clicked.connect(self.remove_selected)
        self.fileTable.itemSelectionChanged.connect(self._selection_changed)
        self.fileTable.deleteRequested.connect(self.remove_selected)
        self.resultTable.copyRequested.connect(self.copy_results)
        self.resultTable.itemSelectionChanged.connect(self._show_details)
        self.showTechCheck.toggled.connect(self._show_details)
        self.showFolderBtn.clicked.connect(self.show_in_folder)
        self.retryBtn.clicked.connect(self.retry_failed)
        self.copyBtn.clicked.connect(self.copy_results)
        self.primaryBtn.clicked.connect(self.start)
        self.encryptCopiesBtn.clicked.connect(self._hand_off)
        self.moreCleanBtn.clicked.connect(lambda: self.cleanMenu.popup(
            self.moreCleanBtn.mapToGlobal(self.moreCleanBtn.rect().bottomLeft())))
        self.cleanEncryptAction.triggered.connect(self.start_one_pass)
        self.includeUncleanCheck.toggled.connect(self._sync_offer)
        self.cancelBtn.clicked.connect(self.win.cancel)
        for cb in (self.shredAfterCheck, self.shredCopiesCheck):
            cb.toggled.connect(self._steps_changed)
        self.moreOptionsRow.toggled.connect(self.update_controls)
        self.outCheck.toggled.connect(self._out_changed)
        self.outEdit.textChanged.connect(self._out_changed)
        self.outBtn.clicked.connect(self.choose_out_dir)
        for w in (self.keepOrientCheck, self.keepIccCheck, self.keepQualityCheck,
                  self.chroma420Check):
            w.toggled.connect(self.update_controls)
        self.omitPartsCheck.toggled.connect(self.update_controls)
        self.keepPartsCheck.toggled.connect(self.update_controls)
        self.pwEdit.textChanged.connect(self.update_controls)
        self.pwConfirmEdit.textChanged.connect(self.update_controls)
        self.pwEdit.returnPressed.connect(self._enter)
        self.pwGenerateBtn.clicked.connect(self._generate_password)
        self._pwEditGuard = SecretFieldGuard(self.pwEdit)
        self._confirmGuard = SecretFieldGuard(self.pwConfirmEdit, paste_allowed=lambda: not self._paste_off(),
                                              on_refused=lambda: self.win.set_status("Can't paste here. Type the password."))
        self.pwConfirmEdit.returnPressed.connect(self._enter)
        self.refresh_rows()

    # ---- helpers
    @staticmethod
    def _group(title: str, name: str) -> QGroupBox:
        """A flat, non-checkable section with a heading. Never setCheckable: unticking would disable the children
        but leave them ticked."""
        g = QGroupBox(title); g.setObjectName(name); g.setFlat(True)
        lay = QVBoxLayout(g); lay.setContentsMargins(0, tokens.SPACE[1], 0, 0); lay.setSpacing(tokens.SPACE[1])
        return g

    @staticmethod
    def _child_box() -> tuple[QWidget, QVBoxLayout]:
        """The container for the options that hang off one parent option: indented, with each child's warning
        directly after it."""
        box = QWidget(); lay = QVBoxLayout(box)
        lay.setContentsMargins(tokens.SPACE[5], 0, 0, 0); lay.setSpacing(tokens.SPACE[1])
        return box, lay

    def _option_view(self) -> m.OptionView:
        ticks = {n: w.isChecked() for n, w in self._opt.items() if w is not None}
        key = self.key_mode() and self.cryptMode == "encrypt"
        return m.option_view(self.tab, self.cryptMode, ticks,
                             m.OptionFacts(frozenset(r.facts.fmt for r in self.rows
                                                     if r.info.run and r.facts.fmt_status == "supported"),
                                           key, key and self.keyPanel.keyFile.usable(),
                                           any(r.key in self.copies for r in self.rows),
                                           bool(self.rows) and all(r.key in self.copies for r in self.rows)))

    @staticmethod
    def _style_table(t: QTableWidget) -> None:
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
        t.verticalHeader().setVisible(False)
        t.verticalHeader().setDefaultSectionSize(36)
        t.setShowGrid(False)
        t.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        t.horizontalHeader().setStretchLastSection(True)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        t.setColumnWidth(0, 164); t.setColumnWidth(1, 200)

    def ticked(self) -> frozenset:
        """Extra steps added by the options. Decided by ui_model.option_view, not from widget visibility, so an option
        that is not shown or not enabled (or not yet un-ticked) never counts."""
        live = self._option_view().live
        return frozenset({"shred"} if live["shred_after"] or live["shred_copies"] else ())

    def _row_ticked(self, r: _Row) -> frozenset:
        """The ticks as they apply to one row: a cleaned copy follows its own shred box, every other row the other one."""
        ticked = self.ticked()
        if self.tab != "encrypt":
            return ticked
        on = self._option_view().live["shred_copies" if r.key in self.copies else "shred_after"]
        return ticked | {"shred"} if on else ticked - {"shred"}

    def steps(self) -> frozenset:
        return m.tab_steps(self.tab, self.ticked())

    def pending(self) -> bool:
        return any(r.busy for r in self.rows)

    def run_rows(self) -> list[_Row]:
        return [r for r in self.rows if r.info.run]

    # ---- the password generator
    def _generate_password(self) -> None:
        dlg = PasswordGeneratorDialog(self.win, current_text=self.pwEdit.text())
        accepted = dlg.exec() == dlg.DialogCode.Accepted
        pw, bits = (dlg.password(), dlg.bits()) if accepted else ("", 0)
        dlg.deleteLater()
        if not accepted or not pw:
            self.pwGenerateBtn.setFocus()
            return
        self._generated, self._generated_bits = pw, bits
        self.pwEdit.setText(pw)                   # textChanged -> update_controls -> _sync_generated keeps the marker
        self.pwConfirmEdit.setText("")
        self.pwReveal.setChecked(True)            # the user must be able to read it to type it again
        self.pwConfirmEdit.setFocus()
        left = guard().remaining_seconds()
        text = "Password filled in and shown. Type it again under Repeat password."
        if left:                                  # the copied password is still on the clipboard
            text += f" The clipboard still holds it for about {left} seconds."
        self.win.set_status(text)
        _announce(self.pwConfirmEdit, tr(text.split(". ")[0] + "."))

    def _sync_generated(self) -> None:
        """The generated marker lives only while the password field still holds exactly the generated text."""
        if self._generated and self.pwEdit.text() != self._generated:
            self._generated, self._generated_bits = "", 0
        on = bool(self._generated)
        self.pwGeneratedLabel.setText(trf("Randomness: about %1 bits.", self._generated_bits) if on else "")
        self.pwGeneratedLabel.setVisible(on and self.confirmBox.isVisibleTo(self.pwBlock))
        off = self._paste_off()
        self.pwConfirmEdit.setPlaceholderText(tr("Type the password. Pasting is off.") if off else "")
        # a mismatch message (set by update_controls) wins over the paste note
        self.pwConfirmEdit.setAccessibleDescription(getattr(self, "_match_desc", "") or (tr("Type the password. Pasting is off.") if off else ""))

    def _generated_active(self) -> bool:
        """True while the password field still holds exactly the generated text."""
        return bool(self._generated) and self.pwEdit.text() == self._generated

    def _paste_off(self) -> bool:
        """Pasting into the repeat field is refused only when the user chose that in Settings and the password is a generated one."""
        return self._generated_active() and settings.current().get("generated_paste") == "block"

    def take_passphrase(self) -> str:
        """Return the passphrase and empty the fields. Show is switched off FIRST and setText('') is used
        (clear() leaves an undo history that Ctrl+Z could bring back once the field is shown again)."""
        pw = self.pwEdit.text()
        self._generated = ""                      # the marker goes first: the fields' change handlers then see a user's value
        self.pwReveal.setChecked(False)
        self.pwEdit.setText(""); self.pwConfirmEdit.setText("")
        if self.tab == "encrypt":
            self.keyPanel.keyFile.keyPwReveal.setChecked(False)
            self.keyPanel.keyFile.keyPwEdit.setText("")
        return pw

    def forget_keys(self) -> None:
        """The window closes or is rebuilt: drop any unlocked key."""
        if self.tab == "encrypt":
            self.keyPanel.forget()

    def key_mode(self) -> bool:
        """Encrypt page with recipient keys (or a key file, when decrypting) instead of a password."""
        return self.tab == "encrypt" and self.credKeysRadio.isChecked()

    def take_credential(self):
        """What unlocks this run, and empty the fields: the password string, or a creds.Keys object."""
        if not self.key_mode():
            return self.take_passphrase()
        texts = self.keyPanel.recipient_texts()         # read first: clearing the password fields locks the key file again
        ident = self.keyPanel.keyFile.identity()
        self.keyPanel.quiet = True
        try:
            self.take_passphrase()          # the password fields are cleared in either mode
            self.keyPanel.take_secrets()
        finally:
            self.keyPanel.quiet = False
        return creds.Keys([] if self.cryptMode == "decrypt" else texts, ident)

    # ---- list management
    def add_paths(self, paths: list[Path]) -> tuple[int, int]:
        """(added, already listed). Results are left (and cleared) only when something new is added; the window says so."""
        have = {r.key for r in self.rows}
        fresh = []
        for p in paths:
            k = m.path_key(p)
            if k not in have:
                have.add(k); fresh.append(Path(os.path.abspath(p)))
        added, dups = len(fresh), len(paths) - len(fresh)
        if fresh and self.mode == "results":
            self._leave_results(clear=True)
        self.rows += [_Row(p) for p in fresh]
        if added:
            self.refresh_rows(); self._ensure_probes()
        return added, dups

    _VIEW_MIN_H = 140

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._apply_narrow()
        if self.mode == "list":
            self._cap_view()

    def _fit_result_rows(self, *_) -> None:
        """Wrapped results need their row height again whenever the Result column changes width."""
        if not self._fitting:
            self._fitting = True
            try:
                self.resultTable.resizeRowsToContents()
            finally:
                self._fitting = False

    def _apply_narrow(self) -> None:
        """Narrow content: the Type and Size columns (Size of the results) are hidden; the data stays. Short content: the
        scope line and the step lists are left out so the tables keep their rows."""
        compact = self.height() < tokens.COMPACT_H
        self.pageScope.setVisible(not compact)
        self.nextTimeLabel.setVisible(not compact)       # advice for next time gives way to the files in a short window
        self.detailPane.setMaximumHeight(60 if compact else 110)
        for box in (self.runStages, self.resultStages):
            box.set_suppressed(compact)
        narrow = self.width() < tokens.NARROW_W
        self.fileTable.setColumnHidden(2, narrow); self.fileTable.setColumnHidden(3, narrow)
        self.resultTable.setColumnHidden(3, narrow)
        self.resultTable.setColumnWidth(1, 150 if narrow else 200)
        self._fit_result_rows()       # the Result column takes what is left

    _EMPTY_CSS = "QFrame#emptyDrop { border: 1px dashed palette(mid); }"
    _HC_DROP_CSS = {"ok": "QTableWidget[dropState], QFrame#emptyDrop[dropState] { border: 3px dashed palette(highlight); }",
                    "refused": "QTableWidget[dropState], QFrame#emptyDrop[dropState] { border: 3px dotted palette(window-text); }"}

    def set_drop_active(self, on: bool, refused: bool = False) -> None:
        """Drag-over feedback: a dashed accent border plus a text cue ("Drop files to add them"), or, when the
        drop would be refused (a run is in progress), a dotted border plus the reason. Cleared with on=False."""
        state = ("refused" if refused else "ok") if on else ""
        if state == self.dropState:
            return
        self.dropState = state; self.dropActive = bool(state)
        for w in (self.fileTable, self.resultTable, self.emptyState):
            w.setProperty("dropState", state)
        if high_contrast_active():
            css = self._HC_DROP_CSS.get(state, "")
            self.setStyleSheet(css); self.emptyState.setStyleSheet(css or self._EMPTY_CSS)
        for w in (self.fileTable, self.resultTable, self.emptyState):
            w.style().unpolish(w); w.style().polish(w); w.update()
        cue = tr("Wait for the current run to finish.") if refused else tr("Drop files to add them")
        self.dropCue.setText(cue)
        self.dropCue.setVisible(bool(state) and self.view.currentIndex() != 0)
        head, sub = tr(_EMPTY[self.tab][0]), tr(_EMPTY[self.tab][1])
        if state:
            head, sub = cue, ""
        elif self.tab == "encrypt" and self.cryptMode == "decrypt":
            head, sub = tr("Add .age files to decrypt"), tr("Drop files ending in .age here.\nYou need the password or key file they were encrypted with.")
        self.emptyState.set_texts(head, sub)

    def _selection_changed(self) -> None:
        self.removeSelectedBtn.setEnabled(self.mode == "list" and not self.win.busy
                                          and bool(self.fileTable.selectionModel().selectedRows()))

    def remove_selected(self) -> None:
        if self.mode != "list":
            return
        gone = {self.fileTable.item(i.row(), 1).data(Qt.UserRole) for i in self.fileTable.selectionModel().selectedRows()}
        self.rows = [r for r in self.rows if r.key not in gone]
        self.fileTable.clearSelection()   # the rows below move up; a kept selection would now point at other files
        self.refresh_rows()
        if self.view.currentIndex() == 0:
            self.restore_focus()          # the last row is gone: the toolbar is hidden, the card's Add files button takes the focus
        self.win.set_status("Ready")      # "Added 1 item" no longer describes the list

    def clear_list(self) -> None:
        if self.win.busy:
            return
        self.take_passphrase()
        self.rows = []
        self._leave_results(clear=True)
        self.win.set_status("Ready")      # the text of the last run ("1 failed ...") no longer describes anything
        self.refresh_rows()
        self.restore_focus()              # the focused Clear list button is now disabled

    def restore_focus(self, prefer: QWidget | None = None) -> None:
        """Put keyboard focus on a predictable control of this page after a state change: Cancel while running, the
        results while they show, otherwise Add files (or `prefer` when it is usable). Nothing happens while the page
        is not the one shown or its body is disabled."""
        if self.win.view() != self.tab:
            return
        first = {"running": self.cancelBtn, "results": self.resultTable if self._results else self.primaryBtn}.get(
            self.mode, prefer or self.add_button())
        for w in (first, self.primaryBtn, self.add_button()):
            if w.isEnabled() and not w.isHidden():
                w.setFocus(Qt.OtherFocusReason)
                return

    def add_button(self) -> QPushButton:
        """The visible "Add files" button: the one in the empty card while the list is empty, else the toolbar's."""
        return self.emptyAddBtn if self.mode == "list" and self.view.currentIndex() == 0 else self.addFilesBtn

    def ask_isolation(self, on: bool) -> None:
        """Show the question before a run, or take it away: the answer counts for one run of the files listed now."""
        self._asked_for = self._listed()
        self.isolationQuestion.setVisible(on)
        self.isolationQuestion.box.setChecked(False)
        if on:
            self.isolationQuestion.ask()

    def _listed(self) -> frozenset:
        return frozenset(r.key for r in self.rows)

    def without_isolation(self) -> bool:
        return not self.isolationQuestion.isHidden() and self.isolationQuestion.box.isChecked()

    def _show_view(self, index: int) -> None:
        """Switch between the empty card, the file table and the results. The toolbar is hidden while the card shows;
        keyboard focus that sat on a card button moves to the toolbar button when the first file arrives."""
        card_focus = self.emptyAddBtn.hasFocus() or self.emptyFolderBtn.hasFocus()
        self.view.setCurrentIndex(index)
        for b in (self.addFilesBtn, self.addFolderBtn, self.removeSelectedBtn, self.clearBtn):
            b.setVisible(not (self.mode == "list" and index == 0) and not (b is self.addFolderBtn and self.tab == "clean"))
        if card_focus and index != 0:
            self.addFilesBtn.setFocus(Qt.OtherFocusReason)

    def _set_mode(self, mode: str) -> None:
        """Options and passphrase are on screen only in the list; a run or its results get the whole height."""
        self.mode = mode
        if mode != "list":
            self.toEncryptBtn.setVisible(False)
            self.toDecryptBtn.setVisible(False)
            self.toCheckBtn.setVisible(False)
        if mode == "list":
            self.moreCleanBtn.setVisible(self.tab == "clean")
        self.optionsScroll.setVisible(mode == "list")

    def _leave_results(self, clear: bool) -> None:
        self._set_mode("list")
        if clear:
            self.rows = []

    def back_to_list(self) -> None:
        """After a run: keep the rows whose items still exist (re-checked), drop the rest."""
        self._set_mode("list")
        self._show_stages("", [])
        keep = [r for r in self.rows if os.path.lexists(r.path)]
        self.rows = []
        for r in keep:
            self.rows.append(_Row(r.path))
        self.win.set_status("Ready")      # the results are gone; so is their summary
        self.refresh_rows(); self._ensure_probes()
        self.restore_focus()

    def _failed_decrypts(self) -> set[str]:
        """Row keys of the .age files the shown run could not decrypt. A folder that was decrypted but not renamed is
        left out: running it again would write a second plaintext copy."""
        if self.tab != "encrypt":
            return set()
        return {row.key for rr, jr, row in self._results
                if jr is not None and rr.status == "Failed" and row.path.suffix.lower() == ".age"
                and jr.error_code != "restore_incomplete"}

    def retry_failed(self) -> None:
        """Back to the list with only the failed files (the others are done) and the focus on the credential."""
        failed = self._failed_decrypts()
        if self.mode != "results" or not failed:
            return
        self.back_to_list()
        self.rows = [r for r in self.rows if r.key in failed]
        self.set_crypt_mode("decrypt"); self._ensure_probes()      # the switch may have been moved over the results
        self.focus_credential()

    def _steps_changed(self) -> None:
        self.refresh_rows(); self._ensure_probes()

    def out_dir(self) -> Path | None:
        """The chosen output folder, or None when the option is not live (not shown, not enabled or unticked) or empty."""
        text = self.outEdit.text().strip()
        if not self._option_view().live["out"] or not text:
            return None
        return Path(text)

    def choose_out_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, tr("Choose the folder for the results"), self.outEdit.text().strip())
        if d:
            self.outEdit.setText(os.path.normpath(d))
            self.outCheck.setChecked(True)

    def _out_changed(self, *_) -> None:
        out_live = self._option_view().live["out"]
        self.outBox.setVisible(out_live)
        d = self.out_dir()
        self._out_problem, note = None, ""
        if out_live:
            if d is None:
                self._out_problem = tr("Choose the folder for the results.")
            elif not output.folder_exists(d):
                self._out_problem = tr("The output folder does not exist.")
            else:
                dirs = [r.path for r in self.rows if r.facts.is_dir and r.info.run]
                if any(m.path_key(d) == m.path_key(x) or m.path_key(d).startswith(m.path_key(x).rstrip("\\/") + os.sep)
                       for x in dirs):
                    self._out_problem = tr("The output folder is inside a folder in the list. Choose another folder.")
                else:
                    st = self.steps()
                    plaintext = ((self.tab == "clean" and "encrypt" not in st)
                                 or (self.tab == "encrypt" and self.cryptMode == "decrypt"))
                    k = (m.path_key(d), plaintext)
                    if k not in self._out_note_cache:
                        try:
                            self._out_note_cache[k] = " ".join(dyn(x) for x in m.out_dir_notes(storage.assess(d), plaintext))
                        except Exception:
                            self._out_note_cache[k] = ""
                    note = self._out_note_cache[k]
        # a warning is word + icon, never colour alone; it replaces the confirmation window (the action is not irreversible)
        self.outNoteLabel.setText(f"⚠ {tr('Warning:')} {note}" if note else ""); self.outNoteLabel.setVisible(bool(note))
        self.outChildren.setVisible(out_live or bool(note))
        self.update_controls()

    # ---- probing (off the GUI thread)
    def _ensure_probes(self) -> None:
        st = self.steps()
        for r in self.rows:
            f = r.facts
            if r.busy or (f.probed and not f.exists):
                continue
            nc = "clean" in st and not f.classified
            ns = "shred" in st and not f.storage_done
            ncount = self.tab != "clean" and (not f.probed or (f.is_dir and not f.counted))
            if not f.probed or nc or ns or ncount:
                r.busy = True
                self.win.submit_probe(self, r, nc, ns, ncount)

    def apply_probe(self, key: str, facts: m.Facts) -> None:
        for r in self.rows:
            if r.key == key:
                r.facts, r.busy = facts, False
                break
        else:
            return
        if self.mode == "list":
            self.refresh_rows()
        self._ensure_probes()

    # ---- rendering
    def set_crypt_mode(self, mode: str) -> None:
        self.cryptMode = mode
        self.modeEncBtn.setChecked(mode == "encrypt"); self.modeDecBtn.setChecked(mode == "decrypt")
        self._credentials_for_mode()
        head, sub = (("Add .age files to decrypt", "Drop files ending in .age here.\n"
                      "You need the password or key file they were encrypted with.") if mode == "decrypt" else _EMPTY["encrypt"])
        head, sub = tr(head), tr(sub)
        self.emptyState.set_texts(head, sub)
        self.refresh_rows()

    def refresh_rows(self) -> None:
        if (self.tab == "encrypt" and self.cryptMode == "encrypt" and self.rows
                and all(r.facts.probed and r.facts.is_age for r in self.rows)):
            self.cryptMode = "decrypt"; self.modeEncBtn.setChecked(False); self.modeDecBtn.setChecked(True)
            self._credentials_for_mode()
        keys = [r.key for r in self.rows]
        dirs = {r.key for r in self.rows if r.facts.is_dir}
        over = m.overlapping(keys, dirs)
        mode = self.cryptMode if self.tab == "encrypt" else "auto"
        self.copies = {k: v for k, v in self.copies.items() if k in set(keys)}
        self.uncleaned &= set(keys)
        for r in self.rows:
            r.info = m.row_info(r.facts, self.tab, self._row_ticked(r), r.key in over, mode)
        if self.mode == "list":
            self._fill_file_table()
            self._show_view(1 if self.rows else 0)
            self._cap_view()
        if self.outCheck.isChecked() and self.mode == "list":
            self._out_changed()      # the listed folders may have changed; re-check the output folder (calls update_controls)
        else:
            self.update_controls()

    def _cap_view(self) -> None:
        """A short list is only as tall as its rows; the rest of the height goes to the options."""
        capped = self.mode == "list" and bool(self.rows)
        if capped:
            short = self.tab == "encrypt" and self.height() < tokens.COMPACT_H      # the inputs come first
            low = self._VIEW_SHORT_H if short else self._VIEW_MIN_H
            self.view.setMinimumHeight(low)
            self.view.setMaximumHeight(low if short else max(low, self.fileTable.contentHeight()))
        else:
            self.view.setMinimumHeight(self._VIEW_MIN_H)
            self.view.setMaximumHeight(16777215)
        # capped: the options follow the table directly and the spare height goes to the bottom spacer
        self._body_lay.setStretch(0, 0 if capped else 100); self._body_lay.setStretch(2, 1 if capped else 0)

    def _type_text(self, f: m.Facts) -> str:
        if not f.probed:
            return ""
        if f.is_dir:
            return tr("Folder")
        if f.fmt_status == "supported" and f.fmt:
            return f.fmt.upper()
        return f.path.suffix.lstrip(".").upper() or tr("File")

    def _size_text(self, f: m.Facts) -> str:
        if f.is_dir:
            if not f.counted:
                return tr("Counting...")
            return trf("%N1 items", f"{f.count}{'+' if f.count_capped else ''}")
        return m.human_size(f.size) if f.probed else ""

    def _theme(self) -> str:
        return tokens.theme_from_palette(self.palette())

    def _fill_file_table(self) -> None:
        t = self.fileTable
        t.setRowCount(len(self.rows))
        grey = self.palette().color(QPalette.Disabled, QPalette.Text)
        for i, r in enumerate(self.rows):
            f = r.facts
            name = f.path.name or str(f.path)
            cells = [dyn(r.info.status), name + ((" " + tr("(folder)")) if f.is_dir else ""), self._type_text(f),
                     self._size_text(f), self._row_note(r)]
            for c, txt in enumerate(cells):
                it = QTableWidgetItem(txt)
                it.setData(Qt.UserRole, r.key)
                if c in (1, 4) and txt:
                    it.setToolTip(safe_tip(str(f.path) if c == 1 else txt))
                if r.info.status in ("Not supported", "Not found", "Not readable"):
                    it.setForeground(grey)
                if c == 0:
                    status_item(it, r.info.status, self._theme())
                elif c == 4 and r.info.note.startswith(m.WARNING_PREFIX):    # a warning is the word and an icon
                    it.setIcon(status_icon("warning", 16, self._theme()))
                t.setItem(i, c, it)
            self._set_note(i, r)
            t.setToolTip("")
        t.resizeRowsToContents()

    def _row_note(self, r: _Row, extra=()) -> str:
        origin = (m.COPY_NOTE if r.key in self.copies else m.UNCLEANED_NOTE if r.key in self.uncleaned else "")
        return dyn(" ".join(x for x in [origin, r.info.note, *extra] if x))

    def _set_note(self, i: int, r: _Row, extra=()) -> None:
        """The Note cell. On the Shred page a row with only location risks shows their causes on one line; the full
        sentences stay in the tooltip and the accessible text."""
        item = self.fileTable.item(i, 4)
        if item is None:
            return
        full = self._row_note(r, extra)
        causes = m.short_risk(r.info.note) if self.tab == "shred" else []
        sep = "\u3001" if i18n.language() == "zh_TW" else ", "
        item.setText(trf("Warning: %1", sep.join(dyn(c) for c in causes)) if causes else full)
        item.setToolTip(safe_tip(full) if full else "")
        item.setData(Qt.AccessibleTextRole, full)

    def _sync_format_card(self, v: m.OptionView) -> None:
        card = v.shown["format_card"]
        is_open = card and self.moreOptionsRow.isChecked()
        self.formatHead.setVisible(card); self.moreOptionsRow.setVisible(card)
        self.moreChildren.setVisible(is_open)
        fmts = [r.facts.fmt for r in self.rows if r.info.run and r.facts.fmt_status == "supported"]
        images = sum(1 for f in fmts if f in m.ICC_FMTS)
        parts = sum(1 for f in fmts if f in m.PART_FMTS)
        self.imagesHead.setText(dyn(f"Images ({m.unit(images, 'file')})" if images
                                    else "Images inside documents and archives"))
        self.imagesHead.setVisible(v.shown["keep_quality"] or v.shown["keep_icc"])
        help_ = tr("No re-encoding. Hidden bytes may stay.")
        if not images:      # only documents and archives are listed: say what the setting reaches
            help_ += " " + tr("Also applies to pictures inside documents and archives.")
        self.keepQualityCheck.setDescription(help_)
        self.partsHead.setText(dyn(f"Documents and archives ({m.unit(parts, 'file')})"))
        self.partsHead.setVisible(v.shown["omit_parts"])
        changed, risky = m.format_summary(v.live) if card else ([], [])
        reenc = v.shown["reencode_hint"]       # saved again is the default: the summary says so while nothing is changed
        summary = (dyn("Changed: " + ", ".join(changed)) if changed else dyn(m.DEFAULT_REENCODE) if reenc
                   else tr("Default settings"))
        self.reencodeHint.setVisible(reenc and bool(changed))
        self.formatSummaryLabel.setText(summary)
        self.moreOptionsRow.setAccessibleDescription(summary)
        hints = {"keep_quality": self.keepQualityHint, "omit_parts": self.omitPartsHint,
                 "keep_parts": self.keepPartsHint}
        warnings = "" if is_open else "\n".join(hints[n].text() for n in risky)
        self.formatWarnLabel.setText(warnings); self.formatWarnLabel.setVisible(bool(warnings))
        for i, r in enumerate(self.rows):       # the Note column says what a changed setting does to that file
            self._set_note(i, r, m.row_setting_note(r.facts.fmt, v.live) if r.info.run else [])
        self.fileTable.resizeRowsToContents()       # the notes may have changed the row heights
        self._cap_view()

    def update_controls(self, *_):
        if self.mode != "list":
            return
        # options: ui_model.option_view decides what is shown, enabled and live. A ticked option that is not shown or not
        # enabled is un-ticked first (each un-tick re-enters this method; the view is read again afterwards).
        for name, w in self._opt.items():
            if name in m.FORMAT_OPTIONS and any(r.info.status == "Checking..." for r in self.rows):
                continue        # formats are unknown until the probes return: a rebuilt list must keep its settings
            v = self._option_view()
            if w.isChecked() and not v.live[name]:
                if w in (self.omitPartsCheck, self.keepPartsCheck):
                    self.abortPartsRadio.setChecked(True)      # a radio group cannot be emptied: the reset goes to the default
                else:
                    w.setChecked(False)
        v = self._option_view()
        for name, w in self._opt.items():
            w.setVisible(v.shown[name]); w.setEnabled(v.enabled[name])
        for name, w in self._opt_notes.items():
            w.setVisible(v.shown[name])
        for w in (self.partsLabel, self.abortPartsRadio):         # the first outcome and the question follow the other two
            w.setVisible(v.shown["omit_parts"]); w.setEnabled(v.enabled["omit_parts"])
        self.omitPartsHint.setVisible(v.shown["omit_parts"] and self.omitPartsCheck.isChecked())
        self._sync_format_card(v)
        n_boxes = sum(1 for w in (self.shredCopiesCheck, self.shredAfterCheck) if not w.isHidden())
        self.nextStepsGroup.setVisible(self.tab != "shred" and n_boxes > 0)
        self.nextStepsGroup.setTitle(tr("After encrypting") if n_boxes > 1 else "")      # a heading over one box says nothing
        self.shredAfterCheck.setText(tr("Shred the originals of the other files after a verified encryption") if v.shown["shred_copies"]
                                     else tr("Shred the originals after a verified encryption"))
        self.shredAfterCheck.setAccessibleName(self.shredAfterCheck.text())
        key_enc = self.key_mode() and self.cryptMode == "encrypt"
        reason_text = dyn((K.shred_after_reason(self.keyPanel.cred_state()) if key_enc else None)
                          or m.SHRED_AFTER_REASON)
        self.shredAfterReason.setText(reason_text)
        st = self.steps(); ticked = self.ticked()
        run_rows = self.run_rows(); infos = [r.info for r in run_rows]
        if self.tab == "clean":
            self.toCheckBtn.setVisible(any(r.facts.fmt == "pdf" for r in self.rows))
            self.noteLabel.setText(dyn(m.options_note(st)))
        # what shredding does and does not promise sits under the box that causes it, only while that box is ticked
        # the About page is not reachable from the Encrypt page, so the full-disk sentence stays here
        shred_note = dyn(m.SHRED_AFTER_NOTE + " " + m.TRAILER) if self.tab == "encrypt" and "shred" in ticked else ""
        after_on = v.live["shred_after"]
        self.shredAfterCheck.setDescription(shred_note if after_on else "")
        self.shredCopiesCheck.setDescription("" if after_on else shred_note)
        if v.shown["shred_after_reason"]:
            self.shredAfterCheck.setAccessibleDescription(reason_text)
        # output folder: only where something is written (Clean and Encrypt)
        out_live = v.live["out"]
        self.outBox.setVisible(out_live)
        self.outChildren.setVisible(out_live or not self.outNoteLabel.isHidden())
        out_reason = (self._out_problem if out_live else None)
        # passphrase block
        encrypting = self.tab == "encrypt" and any(i.action == "encrypt" for i in infos)
        decrypting = self.tab == "encrypt" and any(i.action == "decrypt" for i in infos)
        ps = m.pw_state(self.pwEdit.text(), self.pwConfirmEdit.text(), encrypting, decrypting)
        cred_reason = None
        if self.tab == "encrypt":
            keys = self.key_mode()
            self.credGroup.setVisible(encrypting or decrypting or self.cryptMode == "decrypt")   # the key file can be chosen before any file is listed
            self.pwBlock.setVisible(not keys)       # one panel at a time, so neither reserves the other's height
            self.keyPanel.setVisible(keys)
            if keys:
                cs = self.keyPanel.cred_state()
                cred_reason = K.cred_reason(cs, self.cryptMode == "decrypt")
                own_off = v.shown["own_key"] and not v.enabled["own_key"]
                self.keyPanel.set_own_reason(dyn(self._own_reason(cs)) if own_off else "")
        else:
            self.pwBlock.setVisible(encrypting or decrypting)
        self.confirmBox.setVisible(ps.show_confirm); self.lostPwNotice.setVisible(ps.show_confirm)
        self.pwGrid.setColumnStretch(1, 1 if ps.show_confirm else 0)
        self.strengthLabel.setText(dyn(ps.strength_text)); self.strengthLabel.setVisible(bool(ps.strength_text))
        self.pwWarnLabel.setText(dyn(ps.warning)); self.pwWarnLabel.setVisible(bool(ps.warning))
        self.matchLabel.setText(dyn(ps.match_text)); self.matchLabel.setVisible(bool(ps.match_text))
        bad = ps.match_text.startswith("✗")      # a mismatch: red edge on the repeat field, the message is its description
        if bool(self.pwConfirmEdit.property("invalid")) != bad:
            self.pwConfirmEdit.setProperty("invalid", bad)
            self.pwConfirmEdit.style().unpolish(self.pwConfirmEdit); self.pwConfirmEdit.style().polish(self.pwConfirmEdit)
        self._match_desc = dyn(ps.match_text).lstrip("✗ ") if bad else ""
        self.pwConfirmEdit.setAccessibleDescription(self._match_desc)
        self.pwGenerateBtn.setVisible(ps.show_confirm)
        self.pwGenerateBtn.setEnabled(not self.win.busy)
        self.pwGenerateBtn.setAccessibleDescription(tr("Wait for the run to finish.") if self.win.busy else
                                                    tr("Opens a window that makes a random password. Nothing changes until you choose Use this password."))
        self._sync_generated()
        # reason, label, button
        pw_reason = cred_reason if (self.tab == "encrypt" and self.key_mode()) else ps.reason
        reason = m.disable_reason(self.tab, ticked, len(self.rows), len(run_rows), out_reason or pw_reason,
                                  self.win.busy, self.pending(), self.cryptMode)
        n_shred = (sum(1 for r in run_rows if r.info.action == "encrypt" and "shred" in self._row_ticked(r))
                   if self.tab == "encrypt" and "shred" in ticked else None)
        self.primaryBtn.setText(dyn(m.primary_label(self.tab, ticked, infos, n_shred, self.cryptMode)))
        self.primaryBtn.setEnabled(reason is None)
        shown = dyn(reason) if reason else self.matchLabel.text().lstrip("✗ ") if reason == "" else ""
        self.reasonLabel.setText(shown); self.reasonLabel.setVisible(bool(shown) and bool(self.rows))   # the empty card says it; a mismatch has no reason text of its own
        self.reasonLabel.setAccessibleDescription(shown)      # the accessible name is a fixed label: the reason goes here
        self.primaryBtn.setAccessibleName(self.primaryBtn.text().replace("...", ""))
        self.primaryBtn.setAccessibleDescription(reason or ps.match_text if reason is not None else "")
        self.clearBtn.setEnabled(bool(self.rows))
        self.isolationQuestion.setEnabled(not self.win.busy)
        if not self.isolationQuestion.isHidden() and self._listed() != self._asked_for:
            self.ask_isolation(False)
        self.toEncryptBtn.setVisible(self.tab == "encrypt" and self.cryptMode == "decrypt" and bool(self.rows)
                                     and not run_rows and not self.pending() and all(r.facts.probed for r in self.rows))
        self.toDecryptBtn.setVisible(self.tab == "encrypt" and self.cryptMode == "encrypt" and not run_rows
                                     and not self.pending() and bool(self.rows) and all(r.facts.probed for r in self.rows)
                                     and any(r.facts.is_age for r in self.rows))
        self._sync_ready(reason is None and not shown, run_rows)
        self.moreCleanBtn.setEnabled(reason is None)
        self.moreCard.sync()
        self.outCard.sync()
        self._selection_changed()
        self.pageStateChanged.emit()
        self.win.pageStateChanged.emit()

    def _sync_ready(self, enabled: bool, run_rows: list[_Row]) -> None:
        """The count beside the Clean button, in the place of the disabled reason."""
        show = self.tab == "clean" and enabled
        if show:
            unclean = sum(1 for r in self.rows if r not in run_rows and r.info.status in ("Not supported", "Can't be cleaned"))
            asks = any(r.facts.fmt_status == "supported" and r.facts.fmt in ("pdf", *m.OFFICE_FMTS) for r in run_rows)
            self.readyLabel.setText(dyn(" ".join(m.ready_line(len(run_rows), unclean, asks))))
        self.readyLabel.setVisible(show)

    def reason(self) -> str | None:
        return self.reasonLabel.text() or None if not self.reasonLabel.isHidden() else None

    def _enter(self) -> None:
        if self.primaryBtn.isEnabled():
            self.primaryBtn.click()
            return
        self.win.set_status(self._blocked_text())        # the reason may be hidden (a mismatch has none): say it here
        lab = self.reasonLabel if not self.reasonLabel.isHidden() else self.matchLabel
        if lab.isHidden():
            return
        f = lab.font(); f.setBold(True); lab.setFont(f)
        def undo():
            g = lab.font(); g.setBold(False); lab.setFont(g)
        QTimer.singleShot(700, undo)

    def _blocked_text(self) -> str:
        """Why the primary button is disabled, for the status line."""
        return self.reasonLabel.text() or self.matchLabel.text().lstrip("✗ ") or tr("Nothing to do.")

    # ---- credentials group (Encrypt page): Password or Recipient keys / Key file
    def _build_credentials(self, bl: QVBoxLayout) -> None:
        self.credGroup = QWidget(); self.credGroup.setObjectName("credGroup")
        lay = QVBoxLayout(self.credGroup); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(tokens.SPACE[1])
        row = QHBoxLayout()
        self.credHeading = QLabel(tr("Encrypt with"))      # one row with the radios: the required input stays compact
        row.addWidget(self.credHeading)
        self.credPasswordRadio = QRadioButton(tr("Password")); self.credKeysRadio = QRadioButton(tr("Recipient keys"))
        row.setSpacing(tokens.SPACE[1])
        for b in (self.credPasswordRadio, self.credKeysRadio):
            b.setAutoExclusive(True); b.setProperty("segment", True); b.setMinimumHeight(tokens.TARGET["button_h"]); row.addWidget(b)
        row.addStretch(1)
        self.credPasswordRadio.setChecked(True)
        self.keyPanel = KeyPanel()
        self.keyPanel.setVisible(False)
        lay.addLayout(row); lay.addWidget(self.pwBlock); lay.addWidget(self.keyPanel)
        self._opt["own_key"] = self.keyPanel.ownKeyCheck
        bl.insertWidget(bl.indexOf(self.nextStepsGroup), self.credGroup)     # the required input comes before the optional ones
        self.credPasswordRadio.toggled.connect(self._credentials_changed)
        self.credKeysRadio.toggled.connect(self._credentials_changed)
        self.keyPanel.changed.connect(self.update_controls)
        self.keyPanel.status.connect(lambda t: self.win.set_status(t))
        self._credentials_for_mode()

    def _credentials_for_mode(self) -> None:
        """Heading, second radio and helper line follow the Encrypt / Decrypt switch."""
        if self.tab != "encrypt":
            return
        dec = self.cryptMode == "decrypt"
        self.credHeading.setText(tr("Decrypt with") if dec else tr("Encrypt with"))
        self.credKeysRadio.setText(tr("Key file") if dec else tr("Recipient keys"))
        self.keyPanel.set_decrypt(dec)
        self._cred_helper()

    def _cred_helper(self) -> None:
        """What the password choice means, for screen readers; sighted users read the field labels."""
        self.credPasswordRadio.setAccessibleDescription(
            tr("You type the password the files were encrypted with.") if self.cryptMode == "decrypt"
            else tr("You type the same password to open the files."))

    def _credentials_changed(self, *_) -> None:
        self._cred_helper()
        self.refresh_rows(); self._ensure_probes()

    @staticmethod
    def _own_reason(cs: K.CredState) -> str:
        return "Unlock your key file first." if cs.key_file in (K.KF_LOCKED, K.KF_WRONG_PASSWORD) else "Choose your key file first."

    # ---- options -> StepOptions
    def build_options(self) -> steps.StepOptions:
        st = self.steps()
        clean = "clean" in st
        live = self._option_view().live
        return steps.StepOptions(
            clean=clean, encrypt="encrypt" in st, decrypt_age=self.tab == "encrypt",
            shred=live["shred_after"] if self.tab == "encrypt" else "shred" in st,
            shred_copies=live.get("shred_copies", False),
            copies={str(r.path): self.copies[r.key] for r in self.run_rows() if r.key in self.copies},
            allow_unclean=False,
            keep_orientation=live["keep_orient"],
            keep_icc=live["keep_icc"],
            jpeg_mode="lossless" if live["keep_quality"] else "reencode",
            jpeg_subsampling="420" if live["chroma420"] else "source",
            unknown_members=("keep" if live["keep_parts"] else "omit" if live["omit_parts"] else "abort"),
            out_dir=self.out_dir())

    # ---- run
    def _recheck_exist(self) -> int:
        """Rows whose item has vanished since it was probed become "Not found" (and so leave the run and the
        confirmation). Returns how many changed. Only the existence is looked at; nothing else about a row changes."""
        gone = 0
        for r in self.rows:
            if r.facts.probed and r.facts.exists and not os.path.lexists(r.path):
                r.facts = replace(r.facts, exists=False); gone += 1
        if gone:
            self.refresh_rows()
        return gone

    def start(self) -> None:
        if self.mode == "results":
            self.back_to_list()
            return
        if self.mode != "list":
            return
        gone = self._recheck_exist()      # an item removed since it was listed shows "Not found" and is left out
        self.update_controls()
        noun = "file" if self.tab == "clean" else "item"
        if not self.primaryBtn.isEnabled():
            self.win.set_status((m.unit(gone, noun) + " not found. " if gone else "") + self._blocked_text())
            return
        opts = self.build_options()
        run_rows = self.run_rows()
        self.win.begin_run(self, opts, run_rows)
        if gone:        # the others run; say how many were left out (begin_run has set its own status line)
            self.win.set_status(dyn(m.unit(gone, noun) + " not found and left out of the run.") + " "
                                + self.win.statusLine.text())

    def start_one_pass(self) -> None:
        """"Clean and encrypt...": only the encrypted result is written; the originals are not touched."""
        if self.tab != "clean" or self.mode != "list":
            return
        self._recheck_exist()
        self.update_controls()
        if not self.primaryBtn.isEnabled():
            self.win.set_status(self._blocked_text())
            return
        opts = replace(self.build_options(), encrypt=True, shred=False)
        self.win.begin_run(self, opts, self.run_rows())

    def set_running(self, run_rows: list[_Row], opts: steps.StepOptions | None = None, verify: bool = True) -> None:
        """opts: what the worker was given (the window passes it; without it the options are read from the page)."""
        self._set_mode("running"); self._run_rows = list(run_rows); self._cap_view()
        self.moreCleanBtn.setVisible(False)
        self.nextCard.setVisible(False)
        self._show_view(1)
        self.primaryBtn.setVisible(False); self.cancelBtn.setVisible(True); self.cancelBtn.setEnabled(True)
        self.reasonLabel.setVisible(False); self.readyLabel.setVisible(False)
        # one item: a busy bar (no byte progress is reported); several: N of M. Elapsed seconds show after 1 s.
        self.progressBar.setRange(0, len(run_rows) if len(run_rows) > 1 else 0); self.progressBar.setValue(0)
        self.progressWrap.setVisible(True); self.progressLabel.setVisible(True)
        self.cancelBtn.setToolTip(tr("Stops after the current item."))
        self.restore_focus()      # the primary button that had focus is hidden now
        self._run_verify = verify        # False: keys without a key file, so no trial decrypt is planned
        self._run_opts = opts = opts or self.build_options()
        # from the options, not the boxes: taking the key out of memory re-locks the file and unticks "shred"
        self._run_ticked = frozenset(name for name, on in (("encrypt", self.tab == "clean" and opts.encrypt),
                                                          ("shred", self.tab != "shred" and bool(
                                                              opts.shred or (opts.shred_copies and opts.copies)))) if on)
        self._run_steps = m.tab_steps(self.tab, self._run_ticked)
        self._t0 = self.win.clock()
        self._progress_base = ""
        self._ticker = QTimer(self); self._ticker.setInterval(1000); self._ticker.timeout.connect(self._render_progress)
        self._ticker.start()
        self.mark_progress(0, len(run_rows))

    def _is_copy(self, row: _Row) -> bool:
        """Was this row a cleaned copy in the run being shown."""
        return self._run_opts is not None and str(row.path) in self._run_opts.copies

    def _row_run_ticked(self, row: _Row) -> frozenset:
        """The run's ticks as they applied to one row (the same answer the engine used)."""
        ticked = self._run_ticked
        if self._run_opts is None or self.tab != "encrypt":
            return ticked
        return ticked | {"shred"} if stages.shred_plan(row.path, self._run_opts)[0] else ticked - {"shred"}

    def mark_progress(self, done: int, total: int) -> None:
        self.progressWrap.set_progress(done, total if self.progressBar.maximum() else 0)
        for i, r in enumerate(self._run_rows):
            word = tr("Processed") if i < done else tr("Working...") if i == done else tr("Waiting")
            for j, row in enumerate(self.rows):
                if row is r and self.fileTable.item(j, 0) is not None:
                    it = self.fileTable.item(j, 0)
                    it.setText(word)
                    status_item(it, "Processed" if i < done else "Working..." if i == done else "Waiting", self._theme())
        cur = self._run_rows[done] if done < total else None
        self._show_stages(cur.path.name if cur else "",
                          m.planned_stage_lines(cur.path, self._run_opts, self._run_steps, self._is_copy(cur),
                                                  self._run_verify) if cur else [])
        if done < total:
            self._progress_base = trf("Working on %N1 of %N2: %3", done + 1, total, self._run_rows[done].path.name)
        else:
            self._progress_base = tr("Finishing...")
        self._render_progress()

    def _render_progress(self) -> None:
        secs = int(self.win.clock() - getattr(self, "_t0", self.win.clock()))
        text = getattr(self, "_progress_base", "")
        if secs >= 1:
            text += "  ·  " + trf("%N1 s", secs)
        self.progressLabel.setText(text)

    def _stop_ticker(self) -> None:
        t = getattr(self, "_ticker", None)
        if t is not None:
            t.stop()

    def show_results(self, results: list, log: list[str]) -> None:
        """Build the results table from JobResult fields only (never from message text)."""
        by_key = {m.path_key(r.path): r for r in results}
        tab = self.tab
        run_keys = {r.key for r in self._run_rows}
        data: list[tuple[m.ResultRow, object, _Row]] = []
        for row in self.rows:
            if row.key in run_keys:
                jr = by_key.get(row.key)
                if jr is None:
                    rr = m.ResultRow("Failed", "No result. The state of this item is unknown. See details.", m.human_size(row.facts.size),
                                     ["File: " + str(row.path)] + log[-5:])      # shown through dyn()
                else:
                    after = None
                    if jr.created is not None:
                        try:
                            after = None if jr.created.is_dir() else jr.created.stat().st_size
                        except OSError:
                            after = None
                    rr = m.result_row(jr, tab, self._row_run_ticked(row), row.facts.size, after,
                                      uncleanable=row.info.can_unclean, copy=self._is_copy(row),
                                      risk_lines=self.win._risk_lines(row) if (tab == "shred" or jr.original_removed) else ())
                data.append((rr, jr, row))
            else:
                data.append((m.skipped_row(row.path, row.info, row.facts.size), None, row))
        self._results = data
        t = self.resultTable
        t.setRowCount(len(data))
        for i, (rr, jr, row) in enumerate(data):
            for c, txt in enumerate([dyn(rr.status_cell), row.path.name, dyn(rr.text), rr.size_text]):
                it = QTableWidgetItem(txt)
                if c == 0:
                    status_item(it, rr.status, self._theme())
                elif c == 1:
                    it.setToolTip(safe_tip(str(row.path)))
                elif c == 3:
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if c == 2 and rr.tip:
                    it.setToolTip(safe_tip(dyn(rr.tip))); it.setData(Qt.AccessibleTextRole, f"{txt}. {dyn(rr.tip)}")
                t.setItem(i, c, it)
        t.resizeRowsToContents()
        statuses = [d[0].status for d in data]
        self.summaryLabel.setText(dyn(m.summary_text(statuses))); self.summaryLabel.setVisible(False)   # the banner says it
        risk = [ln for rr, jr, row in data if rr.status in ("Done", "Warning")
                and (tab == "shred" or (jr is not None and jr.original_removed)) for ln in self.win._risk_lines(row)]
        # a skip is neutral only for a file of the other Encrypt/Decrypt mode; a file whose shredding was refused was not encrypted either
        neutral = tab == "encrypt" and not any(rr.status == "Skipped" and row.facts.shred_refusal for rr, _jr, row in data)
        self._set_banner(m.summary_level(statuses, bool(risk), neutral), m.summary_text(statuses, tab), m.risk_causes(risk))
        self.statuses = statuses
        self._fill_offer([jr for _rr, jr, _row in data if jr is not None])
        self.retryBtn.setVisible(bool(self._failed_decrypts()))
        self._set_mode("results"); self._cap_view()
        self._show_view(2)
        self._stop_ticker()
        self.progressWrap.setVisible(False); self.progressLabel.setVisible(False)
        self.cancelBtn.setVisible(False); self.primaryBtn.setVisible(True)
        self.primaryBtn.setText(tr("Back to list")); self.primaryBtn.setEnabled(True)
        self.moreCleanBtn.setVisible(False)
        self.reasonLabel.setVisible(False); self.readyLabel.setVisible(False)
        if data:
            t.selectRow(m.first_problem_index(statuses))
            self._show_details()        # selectRow sends no signal when the same row stays selected
        self.restore_focus()            # no effect while the body is still disabled: the window calls it again afterwards

    def _fill_offer(self, results: list) -> None:
        """The results card: only after a run that cleaned without encrypting and saved at least one copy."""
        self._offer = ([], [])
        opts = self._run_opts
        if self.tab == "clean" and opts is not None and opts.clean and not opts.encrypt:
            unclean = [r.path for r in self.rows if r.facts.probed and r.facts.exists and not r.facts.is_dir
                       and not r.facts.is_age and not r.facts.placeholder and r.facts.classified
                       and not r.facts.class_error and r.facts.fmt_status != "supported"]
            self._offer = m.next_step(results, frozenset({"clean"}), unclean)
        copies, unclean = self._offer
        self.includeUncleanCheck.setChecked(False)
        self.nextCard.setVisible(bool(copies))
        if not copies:
            return
        n = len(copies)
        self.nextBody.setText(dyn("This run saved 1 cleaned copy without encryption." if n == 1
                                  else f"This run saved {n} cleaned copies without encryption."))
        self.includeUncleanCheck.setText(dyn(f"Include files that can't be cleaned ({m.unit(len(unclean), 'file')})"))
        self.includeUncleanCheck.setAccessibleName(self.includeUncleanCheck.text())
        self.includeUncleanCheck.setVisible(bool(unclean))
        self._sync_offer()

    def _sync_offer(self, *_) -> None:
        include = self.includeUncleanCheck.isChecked()
        self.nextUncleanHint.setVisible(include)
        self.includeUncleanCheck.setAccessibleDescription(self.nextUncleanHint.text() if include else "")
        self.encryptCopiesBtn.setText(tr("Encrypt files...") if include else tr("Encrypt copies..."))
        self.encryptCopiesBtn.setAccessibleName(self.encryptCopiesBtn.text().replace("...", ""))
        self.encryptCopiesBtn.setAccessibleDescription(
            tr("Opens the Encrypt page with these files listed. Nothing is encrypted yet."))
        self.nextCard.sync()

    def _hand_off(self) -> None:
        copies, unclean = self._offer
        if self.mode != "results" or not copies:
            return
        self.win.hand_off_to_encrypt(copies, unclean if self.includeUncleanCheck.isChecked() else [])

    def focus_credential(self) -> None:
        w = self.keyPanel.tab_widgets()[0] if self.key_mode() else self.pwEdit
        w.setFocus(Qt.OtherFocusReason)

    _BANNER = {"success": ("✓", None), "warning": ("⚠", "Warning:"), "error": ("✗", "Failed:")}

    def _set_banner(self, level: str, summary: str, causes: list[str]) -> None:
        """Icon + word + counts; never colour alone. The bar colour comes from the token style sheet (by the level property)."""
        glyph, word = self._BANNER[level]
        shown = dyn(summary)
        # the level word is added only when the counts do not already carry it ("3 warnings", "1 failed")
        needs_word = word and not any(k in summary.lower() for k in ("warning", "failed", "not fully shredded"))
        text = f"{glyph} " + (f"{tr(word)} " if needs_word else "") + shown
        if causes:      # every distinct cause once, whatever the number of items
            text += " " + trf(m.RISK_SUMMARY, ("、" if i18n.language() == "zh_TW" else ", ").join(dyn(c) for c in causes))
        self.resultBanner.setText(text)
        _announce(self.resultBanner, text)        # real text for screen readers, announced like the status line
        self.resultBanner.setProperty("level", level)
        if high_contrast_active():      # the token sheet is not applied: system colours only
            self.resultBanner.setStyleSheet("QLabel#resultBanner { border-left: 4px solid palette(window-text); padding: 8px 12px; }")
        self.resultBanner.style().unpolish(self.resultBanner); self.resultBanner.style().polish(self.resultBanner)

    def _show_details(self) -> None:
        sel = self.resultTable.selectionModel().selectedRows()
        if sel and sel[0].row() < len(self._results):
            rr = self._results[sel[0].row()][0]
            lines = rr.details + (rr.technical if self.showTechCheck.isChecked() else [])
            self.detailPane.setPlainText("\n".join(dyn(d) for d in lines))
            _rr, jr, row = self._results[sel[0].row()]
            self._show_stages(row.path.name, m.recorded_stage_lines(jr, self._run_steps, bool(self.win._risk_lines(row)),
                                                                     self._is_copy(row)))
        else:
            self._show_stages("", [])

    def _show_stages(self, name: str, lines: list) -> None:
        """Fill the step list (text on every line, icon beside it); hidden when there is nothing to list."""
        box = self.resultStages if self.mode == "results" else self.runStages
        for b in (self.runStages, self.resultStages):
            b.fill("", [], self._theme())
        box.fill(name, lines, self._theme())

    def results_text(self) -> str:
        lines = ["\t".join(tr(x) for x in ("Status", "Name", "Result", "Size"))]
        for rr, _jr, row in self._results:
            lines.append(f"{dyn(rr.status)}\t{row.path.name}\t{dyn(rr.text)}\t{rr.size_text}")
        return "\n".join(lines)

    def copy_results(self) -> None:
        QApplication.clipboard().setText(self.results_text())
        self.win.set_status(tr("Results copied."))

    def show_in_folder(self) -> None:
        sel = self.resultTable.selectionModel().selectedRows()
        i = sel[0].row() if sel else 0
        if i < len(self._results):
            _rr, jr, row = self._results[i]
            target = jr.created.parent if jr is not None and jr.created is not None else row.path.parent
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def finish_run_ui(self) -> None:
        self._stop_ticker()
        self.progressWrap.setVisible(False); self.progressLabel.setVisible(False)
        self.cancelBtn.setVisible(False); self.primaryBtn.setVisible(True)
