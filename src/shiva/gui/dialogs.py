"""Modal dialogs: PDF/Office category choice.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QPushButton,
                               QVBoxLayout)

from ..i18n import dyn, tr, trf
from .widgets import QLabel, WrapCheckBox, link_button

# ------------------------------------------------------------------ dialogs
class PdfDialog(QDialog):
    """Categories found in one PDF or Office/ODF document (kind "pdf" | "office"). Ticks follow
    default_checked; rows with selectable=False are shown disabled with their reason and are never removed.
    Default button is the non-destructive one."""

    def __init__(self, parent, name: str, cats: list[dict], remaining: int = 0, kind: str = "pdf"):
        super().__init__(parent)
        self.kind = kind
        self.setWindowTitle(trf("Choose what to remove from %1", name))
        self.setMinimumWidth(480)
        box = QVBoxLayout(self)
        intro = QLabel(tr("Ticked categories will be removed."))
        intro.setWordWrap(True); box.addWidget(intro)
        self.boxes: list[tuple[str, QCheckBox]] = []
        self.labels: dict[str, str] = {}
        self.changing: set[str] = set()
        for c in cats:
            label = f"{dyn(c['label'])}: {dyn(c['detail'])}" + (("  " + tr("(changes content)")) if c["content_changing"] else "")
            cb = WrapCheckBox(label); cb.setAccessibleName(label)
            if c.get("selectable", True):
                cb.setChecked(bool(c.get("default_checked", True)))
                self.boxes.append((c["key"], cb))
                self.labels[c["key"]] = c["label"]
                if c["content_changing"]:
                    self.changing.add(c["key"])
                box.addWidget(cb)
            else:
                cb.setChecked(False); cb.setEnabled(False)
                why = QLabel(dyn(c.get("reason", ""))); why.setWordWrap(True); why.setIndent(24)
                cb.setAccessibleDescription(dyn(c.get("reason", "")))
                box.addWidget(cb); box.addWidget(why)
        if kind == "pdf":
            from ..metadata.pdf import pdf_limits
            note = QLabel(tr('Items marked "changes content" alter what the PDF does or holds. Limits:') + "\n- "
                          + "\n- ".join(dyn(x) for x in pdf_limits()))   # limits are shown BEFORE the run, not only in the result
            others = "PDFs"
        else:
            note = QLabel(tr('Items marked "changes content" alter what readers of the document see. '
                             "Unticked items are copied unchanged. Images inside the document are cleaned too."))
            others = "documents"
        note.setWordWrap(True); note.setVisible(False)
        self.limitsLabel = note
        self.limitsBtn = link_button(QPushButton(tr("What this can't remove") if kind == "pdf"
                                                 else tr("What changes content")))
        self.limitsBtn.setAutoDefault(False); self.limitsBtn.setCheckable(True)
        self.limitsBtn.toggled.connect(lambda on: (note.setVisible(on), self.adjustSize()))
        box.addWidget(self.limitsBtn, 0, Qt.AlignLeft); box.addWidget(note)
        self.flattenBox = dict(self.boxes).get("flatten") if kind == "pdf" else None
        if self.flattenBox is not None:
            # flattening supersedes every other category: the others are greyed out while it is ticked
            self.flattenBox.toggled.connect(self._flatten_toggled)
        # Content-changing removals are not confirmed in a second window (only irreversible actions are); the
        # consequence is stated here, next to the ticks, and updates with them.
        self.warnLabel = QLabel(""); self.warnLabel.setWordWrap(True)
        self.warnLabel.setAccessibleName(tr("Warning about the ticked items"))
        self.warnLabel.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        box.addWidget(self.warnLabel)
        for _k, cb in self.boxes:
            cb.toggled.connect(self._update_warning)
        self._update_warning()
        self.useOthersCheck = WrapCheckBox(trf(f"Use these choices for all other {others} (%1)", remaining))
        self.useOthersCheck.setVisible(remaining > 0)
        box.addWidget(self.useOthersCheck)
        row = QHBoxLayout(); row.addStretch(1)
        self.okBtn = QPushButton(tr("Use these choices")); self.okBtn.setDefault(True)
        self.cancelBtn = QPushButton(tr("Cancel")); self.cancelBtn.setAutoDefault(False)
        row.addWidget(self.okBtn); row.addWidget(self.cancelBtn)
        box.addLayout(row)
        self.okBtn.clicked.connect(self._ok); self.cancelBtn.clicked.connect(self.reject)

    def chosen(self) -> list[str]:
        return [k for k, cb in self.boxes if cb.isChecked() and cb.isEnabled()]

    def chosen_changes(self) -> list[str]:
        return [self.labels[k] for k in self.chosen() if k in self.changing]

    def _flatten_toggled(self, on: bool):
        for k, cb in self.boxes:
            if k != "flatten":
                cb.setEnabled(not on)
        self._update_warning()

    def warning_text(self) -> str:
        """The inline warning for what is ticked right now ('' when nothing changes content)."""
        if self.flattenBox is not None and self.flattenBox.isChecked():
            return tr("Warning: every page becomes a picture. Text can't be selected or searched, and links, "
                      "bookmarks, form fields and attachments are lost.")
        changes = self.chosen_changes()
        if changes:
            return trf("Warning: the cleaned copy will not contain %1. Readers will no longer see them.",
                       ", ".join(dyn(c) for c in changes))
        return ""

    def _update_warning(self, *_):
        text = self.warning_text()
        self.warnLabel.setText("⚠ " + text if text else ""); self.warnLabel.setVisible(bool(text))

    def _ok(self):
        self.accept()
