"""Metadata cleaning. Each format module exposes pure functions on bytes (no disk, no GUI):

    clean_xxx(data: bytes, **options) -> CleanOutcome   # raises CleanError / Unsupported
    check_equivalent_xxx(original: bytes, cleaned: bytes) -> None   # raises CleanError if content differs

The caller (job runner) is responsible for the worker subprocess, timeouts, snapshots, output files and shredding.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


ARCHIVE_MEMBER = "archive_member"   # error code: an archive holds a member whose format cannot be cleaned
# error codes of the check for hidden text in a PDF
PDF_PASSWORD = "pdf_password"       # needs a password to open
PDF_SLOW = "pdf_slow"               # stopped by a time limit
PDF_ELSEWHERE = "pdf_elsewhere"     # no copy: hidden text is also in a place outside the pages that stays
# also the values of "no_copy" in the answer to the check: the file can be checked, but no copy can be made
PDF_RESTRICTED = "pdf_restricted"   # owner password
PDF_SIGNED = "pdf_signed"
PDF_FORM = "pdf_form"               # XFA form without ordinary fields
# all a helper may send; the codes of errors.py are the window's own, a file must not be able to cause them
HELPER_CODES = frozenset({ARCHIVE_MEMBER, PDF_PASSWORD, PDF_SLOW, PDF_ELSEWHERE, PDF_RESTRICTED, PDF_SIGNED, PDF_FORM})


class CleanError(Exception):
    """The file is damaged, hostile, or the cleaned result failed an equivalence/metadata check. Nothing downstream may run.

    `code` is an optional machine-readable reason (a constant above). The UI branches on it, never on the message."""

    def __init__(self, *args, code: str | None = None):
        super().__init__(*args)
        self.code = code
        self.path: Path | None = None          # a file the message is about


class CleanCancelled(CleanError):
    """The user cancelled while the cleaning helper ran; nothing was kept."""


class Unsupported(CleanError):
    """Format or variant not supported (refused, never copied through)."""


@dataclass
class CleanOutcome:
    data: bytes
    removed: list[str] = field(default_factory=list)    # metadata categories that were found and removed
    kept: list[str] = field(default_factory=list)       # found but kept (user choice or needed for display)
    content_changed: list[str] = field(default_factory=list)  # removals that alter content (blocks auto-shred unless confirmed)
    warnings: list[str] = field(default_factory=list)
    kept_unclean: list[str] = field(default_factory=list)   # archive members copied unchanged because they cannot be cleaned (policy "keep")

    @property
    def lossless(self) -> bool:
        return not self.content_changed
