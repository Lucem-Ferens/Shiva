"""Settings and About pages (sidebar items below the three functions).
"""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFrame, QGroupBox, QHBoxLayout, QPushButton, QRadioButton, QScrollArea, QVBoxLayout, QWidget

from .. import settings, tokens
from .. import ui_model as m
from ..i18n import dyn, tr, trf
from .widgets import LogoMark, QLabel, WrapCheckBox, link_button

LANGUAGES = (("system", "System default"), ("en", "English"), ("zh_TW", "繁體中文"))
NOTICES_NAME = "THIRD_PARTY_NOTICES.md"


def notices_path() -> Path:
    """Notices file next to the program (frozen build) or at the repository root (source run)."""
    base = Path(sys.argv[0]).resolve().parent if "__compiled__" in globals() else Path(__file__).resolve().parents[3]
    return base / NOTICES_NAME


def _header(page: QWidget, key: str, outer: QVBoxLayout) -> None:
    title, scope = m.TITLES[key]
    page.pageTitle = QLabel(dyn(title)); page.pageTitle.setObjectName("pageTitle")
    page.pageScope = QLabel(dyn(scope)); page.pageScope.setObjectName("pageScope")
    outer.addWidget(page.pageTitle); outer.addWidget(page.pageScope)
    page.pageScope.setVisible(bool(scope))


def _link(text: str) -> QPushButton:
    b = link_button(QPushButton(text))
    b.setAccessibleName(text)
    return b


class SettingsPage(QWidget):
    """Language (pick with the radios, then Apply: choosing alone changes nothing) and Reset saved choices."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setObjectName("page_settings")
        outer = QVBoxLayout(self)
        _header(self, "settings", outer)
        body = QWidget(); cards = QVBoxLayout(body); cards.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); scroll.setFocusPolicy(Qt.NoFocus)
        scroll.setWidget(body); outer.addWidget(scroll, 1)

        self.languageGroup = QGroupBox(tr("Language")); self.languageGroup.setAccessibleName(tr("Language"))
        self.languageGroup.setObjectName("settingsCard")
        gl = QVBoxLayout(self.languageGroup); gl.setContentsMargins(0, 0, 0, 0)
        gl.setSpacing(tokens.SPACE[2])
        self.languageRadios: dict[str, QRadioButton] = {}
        saved = settings.load().get("language", "system")
        for code, label in LANGUAGES:
            r = QRadioButton(tr(label) if code == "system" else label)
            r.setChecked(code == saved); r.setMinimumHeight(tokens.TARGET["radio_h"])
            r.toggled.connect(self._update_apply)
            self.languageRadios[code] = r
            gl.addWidget(r)
        self.languageNote = QLabel(tr("File lists are kept.") + " " + tr("Results, options, passwords and keys are reset."))
        self.languageNote.setObjectName("pageScope"); self.languageNote.setWordWrap(True)
        gl.addWidget(self.languageNote)
        self.applyBtn = QPushButton(tr("Apply")); self.applyBtn.setProperty("primary", True)
        self.applyBtn.clicked.connect(self.apply)
        row = QHBoxLayout(); row.addWidget(self.applyBtn); row.addStretch(1)
        gl.addLayout(row)
        cards.addWidget(self.languageGroup)

        self.generatorGroup = QGroupBox(tr("Password generator")); self.generatorGroup.setAccessibleName(tr("Password generator"))
        self.generatorGroup.setObjectName("settingsCard")
        gg = QVBoxLayout(self.generatorGroup); gg.setContentsMargins(0, 0, 0, 0); gg.setSpacing(tokens.SPACE[2])
        self.pasteBlockCheck = WrapCheckBox(tr("Type a generated password again instead of pasting it"))
        self.pasteBlockCheck.setObjectName("pasteBlockCheck")
        self.pasteBlockCheck.setChecked(settings.current().get("generated_paste") == "block")
        self.pasteBlockCheck.toggled.connect(lambda on: settings.save("generated_paste", "block" if on else "allow"))
        gg.addWidget(self.pasteBlockCheck)
        cards.addWidget(self.generatorGroup)

        self.choicesGroup = QGroupBox(tr("Saved choices")); self.choicesGroup.setAccessibleName(tr("Saved choices"))
        self.choicesGroup.setObjectName("settingsCard")
        cl = QHBoxLayout(self.choicesGroup); cl.setContentsMargins(0, 0, 0, 0)
        self.resetBtn = QPushButton(tr("Reset saved choices"))
        self.resetBtn.clicked.connect(win.reset_saved_choices)
        cl.addWidget(self.resetBtn); cl.addStretch(1)
        cards.addWidget(self.choicesGroup)
        cards.addStretch(1)
        self.statusSlot = QVBoxLayout(); self.statusSlot.setContentsMargins(0, 0, 0, 0); outer.addLayout(self.statusSlot)
        self._saved = saved
        self._update_apply()

    def selected(self) -> str:
        return next(c for c, r in self.languageRadios.items() if r.isChecked())

    def _update_apply(self) -> None:
        """Apply and what it resets show only while another language is picked."""
        changed = self.selected() != self._saved
        for w in (self.languageNote, self.applyBtn):
            w.setVisible(changed)
        self.applyBtn.setEnabled(changed)
        self.applyBtn.setAccessibleDescription(self.languageNote.text() if changed else "")

    def saved_reset(self) -> None:
        """The saved language is gone (back to the system default): the radios show that."""
        self._saved = "system"
        self.languageRadios["system"].setChecked(True)
        self.pasteBlockCheck.blockSignals(True); self.pasteBlockCheck.setChecked(False); self.pasteBlockCheck.blockSignals(False)
        self._update_apply()

    def apply(self) -> None:
        self.win.switch_language(self.selected())

    def focus_language(self) -> None:
        self.languageRadios[self.selected()].setFocus()


class AboutPage(QWidget):
    """Name, version, licence, and the two help entries."""

    def __init__(self, win):
        super().__init__()
        from .. import __version__
        self.win = win
        self.setObjectName("page_about")
        outer = QVBoxLayout(self)
        _header(self, "about", outer)
        text = trf("Version %1", __version__)
        if __version__.startswith("0.0."):
            text += " " + tr("(early version)")
        self.versionLabel = QLabel(text)
        self.versionLabel.setObjectName("aboutVersion")
        self.logo = LogoMark(64)
        brand = QHBoxLayout(); brand.setSpacing(tokens.SPACE[4])
        brand.addWidget(self.logo, 0, Qt.AlignVCenter); brand.addWidget(self.versionLabel, 1, Qt.AlignVCenter)
        outer.addSpacing(tokens.SPACE[2]); outer.addLayout(brand); outer.addSpacing(tokens.SPACE[3])
        for text in (tr("Clean file metadata, encrypt and decrypt with age, and shred files (best effort)."),
                     tr("Free software, licence GPL-3.0-or-later.")):
            lab = QLabel(text); lab.setWordWrap(True)
            outer.addWidget(lab)
        self.aboutShreddingBtn = _link(tr(m.ABOUT_LINK))
        self.aboutShreddingBtn.clicked.connect(win.show_about_shredding)
        outer.addSpacing(tokens.SPACE[2])
        outer.addWidget(self.aboutShreddingBtn, 0, Qt.AlignLeft)
        self.noticesBtn = _link(tr("Show third-party notices"))
        self.noticesBtn.clicked.connect(self.open_notices)
        outer.addWidget(self.noticesBtn, 0, Qt.AlignLeft)
        self.noticesBtn.setVisible(notices_path().is_file())
        outer.addStretch(1)
        self.statusSlot = QVBoxLayout(); self.statusSlot.setContentsMargins(0, 0, 0, 0); outer.addLayout(self.statusSlot)

    def open_notices(self) -> None:
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(notices_path()))):
            self.win.set_status(tr("Third-party notices couldn't be opened.") + " "
                                + trf("See %1 in the program folder.", NOTICES_NAME))
