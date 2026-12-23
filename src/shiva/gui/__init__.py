"""Shiva window: the Check page, and the Clean metadata and Encrypt pages, each with its own file list.

Rules and wording live in `ui_model` (Qt-free); this package only builds widgets and runs jobs.
"""
from .dialogs import PdfDialog
from .page import TabPage, _EMPTY, _Row
from .widgets import NavButton, apply_theme, high_contrast_active
from .window import MainWindow, _KEEP, _OFFICE_FMTS, _ProbeBridge, _Worker, main

__all__ = ["PdfDialog", "TabPage", "NavButton", "MainWindow",
           "apply_theme", "high_contrast_active", "main",
           "_EMPTY", "_Row", "_KEEP", "_OFFICE_FMTS", "_ProbeBridge", "_Worker"]
