"""The window of "Clean and encrypt...": asks what locks the files, before anything is written. The fields are emptied
however the window is left."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLineEdit, QPushButton, QRadioButton, QScrollArea,
                               QStackedWidget, QVBoxLayout, QWidget)

from .. import creds, key_model as K, settings, tokens
from .. import ui_model as m
from ..i18n import dyn, tr
from .clipboard import SecretFieldGuard, guard
from .keypanel import KeyPanel
from .passgen import PasswordGeneratorDialog
from .widgets import QLabel, Reveal, _announce


def _line(text: str = "", name: str = "") -> QLabel:
    lab = QLabel(text); lab.setWordWrap(True)
    if name:
        lab.setObjectName(name)
    return lab


class CleanEncryptDialog(QDialog):
    def __init__(self, parent, n_files: int, n_skipped: int, notes: list[str]):
        super().__init__(parent)
        self.n_files = n_files
        self._generated = ""
        title = dyn(f"Clean and encrypt {m.unit(n_files, 'file')}")
        self.setWindowTitle(title); self.setModal(True); self.setMinimumWidth(520)
        box = QVBoxLayout(self)
        box.setContentsMargins(*(tokens.SPACE[5],) * 4); box.setSpacing(tokens.SPACE[3])
        box.addWidget(_line(title, "confirmTitle"))
        box.addWidget(_line(tr("No unencrypted copy is saved. The originals are kept.")))
        self.checkLine = _line()
        box.addWidget(self.checkLine)
        if n_skipped:
            box.addWidget(_line(dyn(f"{m.unit(n_skipped, 'file')} can't be cleaned and will be skipped.")))
        for n in notes:
            box.addWidget(_line(dyn(n)))

        row = QHBoxLayout()
        self.passwordRadio = QRadioButton(tr("Password")); self.keysRadio = QRadioButton(tr("Recipient keys"))
        for b in (self.passwordRadio, self.keysRadio):
            b.setAutoExclusive(True); b.setProperty("segment", True); b.setMinimumHeight(tokens.TARGET["button_h"])
            row.addWidget(b)
        row.addStretch(1)
        self.passwordRadio.setChecked(True)
        box.addLayout(row)

        pw = QWidget(); pl = QVBoxLayout(pw); pl.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout(); top.addWidget(_line(tr("Password"), "fieldLabel"), 1)
        self.generateBtn = QPushButton(tr("&Generate...")); self.generateBtn.setAccessibleName(tr("Generate a password"))
        top.addWidget(self.generateBtn); pl.addLayout(top)
        self.pwEdit = QLineEdit(); self.pwEdit.setEchoMode(QLineEdit.Password); self.pwEdit.setAccessibleName(tr("Password"))
        pl.addWidget(self.pwEdit)
        self.strengthLabel, self.warnLabel = _line(), _line("", "statusWarning")
        pl.addWidget(self.strengthLabel); pl.addWidget(self.warnLabel)
        pl.addWidget(_line(tr("Repeat password"), "fieldLabel"))
        self.confirmEdit = QLineEdit(); self.confirmEdit.setEchoMode(QLineEdit.Password)
        self.confirmEdit.setAccessibleName(tr("Repeat password"))
        pl.addWidget(self.confirmEdit)
        self.matchLabel = _line()
        pl.addWidget(self.matchLabel); pl.addWidget(_line(dyn(m.LOST_PW))); pl.addStretch(1)
        self.reveal = Reveal([self.pwEdit, self.confirmEdit])

        self.keyPanel = KeyPanel()
        # nothing is shredded from this window, so its key file line does not speak of shredding
        self.keyPanel.keyFile.helperLabel.setText(tr("Used to verify the encrypted files and to encrypt to your own key."))
        self.stack = QStackedWidget(); self.stack.addWidget(pw); self.stack.addWidget(self.keyPanel)
        scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); scroll.setWidget(self.stack)
        scroll.setMinimumHeight(240)
        box.addWidget(scroll, 1)

        self.statusLabel = _line(); self.statusLabel.setVisible(False)
        box.addWidget(self.statusLabel)
        self.reasonLabel = _line(); self.reasonLabel.setAccessibleName(tr("Why the button is disabled"))
        box.addWidget(self.reasonLabel)
        buttons = QHBoxLayout(); buttons.addStretch(1)
        self.cancelBtn = QPushButton(tr("&Cancel"))      # auto-default: Enter on it cancels, never starts
        self.okBtn = QPushButton(title); self.okBtn.setProperty("primary", True); self.okBtn.setDefault(True)
        buttons.addWidget(self.cancelBtn); buttons.addWidget(self.okBtn)
        box.addLayout(buttons)

        self._pwGuard = SecretFieldGuard(self.pwEdit)
        self._confirmGuard = SecretFieldGuard(self.confirmEdit, paste_allowed=lambda: not self._paste_off(),
                                              on_refused=lambda: self._say("Can't paste here. Type the password."))
        self.keyPanel.status.connect(self._say)
        self.cancelBtn.clicked.connect(self.reject)
        self.okBtn.clicked.connect(self.accept)
        self.generateBtn.clicked.connect(self._generate)
        self.pwEdit.textChanged.connect(self._sync)
        self.confirmEdit.textChanged.connect(self._sync)
        self.passwordRadio.toggled.connect(self._sync)
        self.keyPanel.changed.connect(self._sync)
        self.finished.connect(lambda code: self._done(code))
        self._secret: object = None
        self.resize(560, 620)
        self._sync()
        self.pwEdit.setFocus()

    def _say(self, text: str) -> None:
        text = dyn(text)
        self.statusLabel.setText(text); self.statusLabel.setVisible(bool(text))
        _announce(self.statusLabel, text)

    def keyPressEvent(self, e) -> None:
        # Enter inside the key panel belongs to the panel (it unlocks the key file): it must not press the main button
        focus = self.focusWidget()
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and focus is not None and self.keyPanel.isAncestorOf(focus):
            e.accept()
            return
        super().keyPressEvent(e)

    def _paste_off(self) -> bool:
        return bool(self._generated) and self.pwEdit.text() == self._generated \
            and settings.current().get("generated_paste") == "block"

    def _generate(self) -> None:
        dlg = PasswordGeneratorDialog(self, current_text=self.pwEdit.text())
        accepted = dlg.exec() == dlg.DialogCode.Accepted
        pw = dlg.password() if accepted else ""
        dlg.deleteLater()
        if not pw:
            return
        self._generated = pw
        self.pwEdit.setText(pw); self.confirmEdit.setText("")
        self.reveal.setChecked(True)            # it has to be readable to be typed again
        self.confirmEdit.setFocus()
        text = "Password filled in and shown. Type it again under Repeat password."
        left = guard().remaining_seconds()
        if left:                                # the copied password is still on the clipboard
            text += f" The clipboard still holds it for about {left} seconds."
        self._say(text)

    def _sync(self, *_) -> None:
        keys = self.keysRadio.isChecked()
        self.stack.setCurrentIndex(1 if keys else 0)
        verified = True
        if keys:
            kf = self.keyPanel.keyFile
            usable = kf.usable()
            self.keyPanel.ownKeyCheck.setEnabled(usable)
            state = self.keyPanel.cred_state()
            locked = state.key_file in (K.KF_LOCKED, K.KF_WRONG_PASSWORD)
            self.keyPanel.set_own_reason("" if usable else tr("Unlock your key file first.") if locked
                                         else tr("Choose your key file first."))
            reason = K.cred_reason(state, False)
            verified = usable
        else:
            ps = m.pw_state(self.pwEdit.text(), self.confirmEdit.text(), True)
            reason = ps.reason if ps.reason != "" else ps.match_text.lstrip("✗ ")
            self.strengthLabel.setText(dyn(ps.strength_text)); self.strengthLabel.setVisible(bool(ps.strength_text))
            self.warnLabel.setText(dyn(ps.warning)); self.warnLabel.setVisible(bool(ps.warning))
            self.matchLabel.setText(dyn(ps.match_text)); self.matchLabel.setVisible(bool(ps.match_text))
        off = self._paste_off()
        self.confirmEdit.setPlaceholderText(tr("Type the password. Pasting is off.") if off else "")
        # "verified" is said only when a trial decrypt will run
        self.checkLine.setText(tr("Each result is encrypted and verified by trial decrypt.") if verified
                               else tr("Without your key file, the results are not verified."))
        self.reasonLabel.setText(dyn(reason) if reason else ""); self.reasonLabel.setVisible(bool(reason))
        self.okBtn.setEnabled(reason is None)
        self.okBtn.setAccessibleDescription(self.reasonLabel.text())

    def _done(self, code: int) -> None:
        """Take what was entered (only when accepted) and empty every field."""
        keys = self.keysRadio.isChecked()
        secret: object = None
        if code == QDialog.Accepted:
            secret = (creds.Keys(self.keyPanel.recipient_texts(), self.keyPanel.keyFile.identity()) if keys
                      else self.pwEdit.text())
        self._generated = ""
        self.reveal.setChecked(False)
        self.pwEdit.setText(""); self.confirmEdit.setText("")
        self.keyPanel.quiet = True
        self.keyPanel.keyFile.keyPwReveal.setChecked(False)
        self.keyPanel.keyFile.keyPwEdit.setText("")
        self.keyPanel.forget()
        self._secret = secret

    def take_credential(self):
        """The password or keys of an accepted window (once); None otherwise."""
        secret, self._secret = self._secret, None
        return secret


def ask(parent, n_files: int, n_skipped: int, notes: list[str]):
    """Show the window; the password string or creds.Keys, or None when cancelled."""
    dlg = CleanEncryptDialog(parent, n_files, n_skipped, notes)
    try:
        dlg.exec()
        return dlg.take_credential()
    finally:
        dlg.deleteLater()


__all__ = ["CleanEncryptDialog", "ask"]
