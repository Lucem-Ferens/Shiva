"""The Check page in the window: what it shows, what it refuses, and that a copy is saved only after its second check."""
import ast
import inspect
import os
import re
import sys
import threading
import time
from pathlib import Path

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"
pytest.importorskip("PySide6")

from PySide6.QtCore import QPointF, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from shiva import check_model as c  # noqa: E402
from shiva import errors, i18n  # noqa: E402
from shiva.gui import MainWindow, check  # noqa: E402
from shiva.metadata import PDF_PASSWORD, PDF_RESTRICTED, CleanError, runner  # noqa: E402
from test_metadata_pdf_hidden import SECRET, VISIBLE, make, show  # noqa: E402

QApplication.instance() or QApplication([])
BOX = (0.1, 0.1, 0.3, 0.2)


def answer(**kw):
    return {"pages": 3, "found": [], "different": [], "layers": [], "faint": [], "not_compared": [], "redact": [], "incomplete": False, "no_copy": ""} | kw


def hit(page=1, text="IGNORE", reason="covered", box=BOX):
    return {"page": page, "text": text, "reason": reason, "boxes": [box]}


REPORT = {"outcome": "checked", "pages": 3, "pictures": [], "traces": [], "faint": [], "not_compared": [], "redact": [], "also_in": [],
          "not_searched": []}


class Engine:
    """Stands in for the helper: the answers for the original and for the copy."""

    def __init__(self, monkeypatch):
        self.first, self.second, self.error = answer(found=[hit(), hit(2, "SECOND")]), answer(), None
        self.drawn: list = []
        self.asked: list = []            # (what, isolated) of every call
        self.refuse: set = set()         # what Windows does not isolate
        self.hold: threading.Event | None = None
        monkeypatch.setattr(runner, "inspect_bytes", self.inspect)
        monkeypatch.setattr(runner, "unhide_bytes", self.unhide)
        monkeypatch.setattr(runner, "page_picture", self.picture)

    def _isolated(self, what, isolated):
        self.asked.append((what, isolated))
        if isolated and what in self.refuse:
            raise CleanError("no", code=errors.NOT_ISOLATED)

    def unhide(self, data, faint, cancel=None, *, isolated=True):
        self._isolated("unhide", isolated)
        return b"%PDF-copy", REPORT

    def inspect(self, data, cancel=None, *, isolated=True):
        self._isolated("second" if data == b"%PDF-copy" else "check", isolated)
        while self.hold is not None and not self.hold.is_set():
            if cancel.is_set():
                raise check.CleanCancelled("Cancelled")
            time.sleep(0.01)
        got = self.second if data == b"%PDF-copy" else self.error or self.first
        if isinstance(got, Exception):
            raise got
        return got

    def picture(self, data, page, cancel=None, *, isolated=True):
        self._isolated("picture", isolated)
        self.drawn.append((data == b"%PDF-copy", page))
        return 2, 2, bytes(12)


@pytest.fixture
def engine(monkeypatch):
    return Engine(monkeypatch)


@pytest.fixture
def w():
    win = MainWindow()
    win.resize(1000, 700); win.show(); QApplication.processEvents()
    yield win


@pytest.fixture
def pdf(tmp_path):
    p = tmp_path / "report.pdf"
    p.write_bytes(b"%PDF-original")
    return p


def until(test, timeout=30.0):
    end = time.monotonic() + timeout
    while not test() and time.monotonic() < end:
        QApplication.processEvents(); time.sleep(0.005)
    assert test()


def checked(w, path):
    pg = w.checkPage
    w.add_paths([path])
    until(lambda: pg.state != "checking" and not w.busy)
    return pg


def ready(w, path):
    pg = checked(w, path)
    pg.primaryBtn.click()
    until(lambda: pg.state != "making")
    return pg


def rows(pg):
    t = pg.tree
    return [(t.topLevelItem(i).text(0), [t.topLevelItem(i).child(k).text(0) for k in range(t.topLevelItem(i).childCount())])
            for i in range(t.topLevelItemCount())]


def plain(text):
    return text.replace("\u2068", "").replace("\u2069", "")


# ---------------------------------------------------------------- start and result
def test_it_is_the_first_page(w):
    assert w.view() == "check" and w.checkPage.state == "empty" and w.checkPage.emptyState.addBtn.isVisible()
    assert not w.checkPage.primaryBtn.isVisible() and not w.checkPage.banner.isVisible()


def test_findings_are_listed_and_the_first_is_shown(w, pdf, engine):
    pg = checked(w, pdf)
    assert pg.state == "found" and "Hidden text found. Places: 2. Pages affected: 2." in pg.banner.text() and pg.banner.text().startswith("⚠")
    assert [(a, [plain(x) for x in b]) for a, b in rows(pg)] == [("Page 1 (1)", ["Covered: IGNORE"]), ("Page 2 (1)", ["Covered: SECOND"])]
    assert pg.detail.toPlainText() == "IGNORE" and pg.countLabel.text() == "1 of 2" and pg.primaryBtn.text() == "Make copy"
    until(lambda: engine.drawn == [(False, 1)] and pg.picture.image is not None)
    pg.nextBtn.click()
    assert pg.page == 2 and pg.detail.toPlainText() == "SECOND" and not pg.nextBtn.isEnabled()


def test_nothing_found_offers_no_copy(w, pdf, engine):
    engine.first = answer()
    pg = checked(w, pdf)
    assert pg.banner.text() == c.NOTHING and not pg.primaryBtn.isVisible() and pg.nothingLabel.isVisible()
    w._press_primary()
    assert w.statusLine.text() == "No copy to make: these checks found no hidden text."


def test_faint_text_needs_its_box(w, pdf, engine):
    engine.first = answer(faint=[hit(reason="faint")])
    pg = checked(w, pdf)
    assert not pg.primaryBtn.isVisible() and pg.faintCheck.isVisible() and not pg.faintCheck.isChecked()
    w._press_primary()
    assert "faint text" in w.statusLine.text()
    pg.faintCheck.setChecked(True)
    assert pg.primaryBtn.isVisible()


def test_a_restricted_file_is_checked_only(w, pdf, engine):
    engine.first["no_copy"] = PDF_RESTRICTED
    pg = checked(w, pdf)
    assert pg.state == "found" and not pg.primaryBtn.isVisible() and pg.noteLabel.text() == c.NO_COPY[PDF_RESTRICTED]
    w._press_primary()
    assert w.statusLine.text() == c.NO_COPY[PDF_RESTRICTED]


def test_the_shortcut_says_nothing_about_the_check_on_other_pages(w, pdf, engine):
    checked(w, pdf)
    w.nav["settings"].setChecked(True)
    w.set_status("Ready")
    w._press_primary()
    assert w.statusLine.text() == "Ready" and w.checkPage.state == "found"


def test_previous_and_next_start_from_the_row(w, pdf, engine):
    engine.first["not_compared"] = [{"page": 3, "what": "text inside a font"}]
    pg = checked(w, pdf)
    pg.tree.setCurrentItem(pg.tree.topLevelItem(1))
    pg.nextBtn.click()
    assert pg.countLabel.text() == "2 of 2"
    pg.tree.collapseAll(); pg.tree.setCurrentItem(pg.tree.topLevelItem(0))
    assert not pg.prevBtn.isEnabled()
    pg.nextBtn.click()
    assert pg.countLabel.text() == "1 of 2"
    pg.tree.setCurrentItem(pg.tree.topLevelItem(2).child(0))
    assert not pg.nextBtn.isEnabled() and pg.page == 3
    pg.prevBtn.click()
    assert pg.countLabel.text() == "2 of 2"
    pg.pagePrevBtn.click()
    assert pg.page == 1 and pg.countLabel.text() == "2 of 2"


@pytest.mark.parametrize("error, text", [(CleanError("x", code=PDF_PASSWORD), c.CHECK_CODES[PDF_PASSWORD]), (CleanError("engine words"), c.CHECK_FAILED),
                                         (ValueError("odd"), c.CHECK_FAILED)])
def test_a_file_that_cannot_be_checked(w, pdf, engine, error, text):
    engine.error = error
    pg = checked(w, pdf)
    assert pg.state == "failed" and pg.emptyState.text() == text and pg.emptyState.addBtn.isVisible()


def test_an_answer_about_no_page_is_a_failure(w, pdf, engine):
    engine.first = answer(pages=0)
    assert checked(w, pdf).state == "failed"


def test_too_large_and_missing(w, pdf, engine, monkeypatch, tmp_path):
    assert checked(w, tmp_path / "gone.pdf").emptyState.text() == "This file can't be read."
    monkeypatch.setattr(runner, "MAX_BYTES", 3)
    assert "256 MB" in checked(w, pdf).emptyState.text()


def test_another_kind_of_file_through_the_real_helper(w, tmp_path):
    path = tmp_path / "notes.pdf"
    path.write_bytes(b"just some words")
    assert checked(w, path).emptyState.text() == "This file can't be opened as a PDF."


def test_the_clean_page_points_here_when_a_pdf_is_listed(w, tmp_path):
    page = w.pages["clean"]
    w.nav["clean"].setChecked(True)
    (tmp_path / "a.txt").write_text("x", encoding="utf-8")
    (tmp_path / "b.pdf").write_bytes(make(VISIBLE))
    w.add_paths([tmp_path / "a.txt"]); w.wait_for_probes()
    assert not page.toCheckBtn.isVisible()
    w.add_paths([tmp_path / "b.pdf"]); w.wait_for_probes()
    assert page.toCheckBtn.isVisible()
    page.toCheckBtn.click()
    assert w.view() == "check"


# ---------------------------------------------------------------- refusals and cancel
def test_cancel_before_a_thread_took_the_job(w, pdf, engine):
    free = threading.Event()
    for _ in range(2):
        w.checkPage._pool.submit(free.wait)
    w.add_paths([pdf])
    w.checkPage.cancel()
    free.set()
    until(lambda: not w.busy)
    assert w.checkPage.state == "empty" and w.statusLine.text() == "Cancelled. Nothing was changed."


def test_one_file_at_a_time(w, pdf, tmp_path, engine):
    for paths in ([pdf, pdf], [tmp_path]):
        w.add_paths(paths)
        assert w.checkPage.state == "empty" and w.statusLine.text() == "Check one file at a time."


def test_cancel(w, pdf, engine):
    engine.hold = threading.Event()
    w.add_paths([pdf])
    assert w.busy and not w.nav["clean"].isEnabled() and w.checkPage.cancelBtn.hasFocus()
    w.add_paths([pdf])
    assert w.statusLine.text() == check.BUSY_TEXT
    w.checkPage.cancelBtn.click()
    until(lambda: not w.busy)
    assert w.checkPage.state == "empty" and w.statusLine.text() == "Cancelled. Nothing was changed."


def test_closing_during_a_check(w, pdf, engine):
    engine.hold = threading.Event()
    w.add_paths([pdf])
    w.close()
    assert w.isVisible()
    until(lambda: not w.isVisible())


# ---------------------------------------------------------------- the copy
def test_copy_is_checked_then_saved(w, pdf, engine):
    pg = ready(w, pdf)
    assert pg.state == "ready" and list(pdf.parent.iterdir()) == [pdf]                 # nothing on disk before Save copy
    assert pg.banner.text() == "Not saved yet. " + c.AGAIN and pg.backBtn.hasFocus() and plain(pg.reviewLabel.text()).endswith("Saves as report.copy.pdf")
    until(lambda: (True, 1) in engine.drawn)
    w.add_paths([pdf])
    assert pg.state == "ready" and "go back to the findings" in w.statusLine.text()
    pg.primaryBtn.click()
    until(lambda: pg.state == "saved")
    assert (pdf.parent / "report.copy.pdf").read_bytes() == b"%PDF-copy" and pdf.read_bytes() == b"%PDF-original"
    assert pg.primaryBtn.text() == "Show in folder" and plain(pg.banner.text()).startswith("Saved report.copy.pdf.")


def test_an_existing_copy_is_kept(w, pdf, engine):
    old = pdf.parent / "report.copy.pdf"
    old.write_bytes(b"mine")
    pg = ready(w, pdf)
    pg.primaryBtn.click()
    until(lambda: pg.state == "saved")
    assert old.read_bytes() == b"mine" and pg.saved.name == "report.copy (1).pdf" and "number was added" in w.statusLine.text()


@pytest.mark.parametrize("second, text", [(answer(found=[hit()]), c.STILL_FOUND), (CleanError("x"), c.NOT_FINISHED), (answer(pages=2), c.STILL_FOUND)])
def test_no_copy_when_the_second_check_does_not_pass(w, pdf, engine, second, text):
    engine.second = second
    pg = ready(w, pdf)
    assert pg.state == "found" and pg.copy is None and text in pg.banner.text() and pg.banner.text().count("⚠") == 1
    assert list(pdf.parent.iterdir()) == [pdf]


def test_back_returns_to_the_same_finding(w, pdf, engine):
    pg = checked(w, pdf)
    pg.nextBtn.click()
    pg.primaryBtn.click()
    until(lambda: pg.state == "ready")
    pg.backBtn.click()
    assert pg.state == "found" and pg.copy is None and pg.detail.toPlainText() == "SECOND"


def test_a_failed_save_keeps_the_copy(w, pdf, engine, monkeypatch, tmp_path):
    pg = ready(w, pdf)
    real = runner.write_new

    def full(*_a):
        raise OSError("disk full")
    monkeypatch.setattr(runner, "write_new", full)
    pg.primaryBtn.click()
    w.close()                                       # asked to close while it saves
    until(lambda: pg.state != "saving")
    assert w.isVisible() and pg.state == "ready" and pg.copy is not None and pg.folderBtn.isVisible() and "couldn't be saved" in w.statusLine.text()
    monkeypatch.setattr(runner, "write_new", real)
    other = tmp_path / "other"; other.mkdir()
    monkeypatch.setattr(check.QFileDialog, "getExistingDirectory", lambda *_a: str(other))
    pg.folderBtn.click()
    until(lambda: pg.state == "saved")
    assert (other / "report.copy.pdf").exists()


def test_a_copy_that_could_not_be_read_back_is_named(w, pdf, engine, monkeypatch):
    pg = ready(w, pdf)
    monkeypatch.setattr(runner.Path, "read_bytes", lambda *_a: (_ for _ in ()).throw(PermissionError("locked")))
    pg.primaryBtn.click()
    w._press_primary()
    until(lambda: pg.state != "saving")
    assert pg.state == "ready" and plain(w.statusLine.text()).startswith("report.copy.pdf was written but could not be read back")


@pytest.mark.parametrize("fails", [True, False])
def test_the_note_to_wait_goes_when_the_run_ends(w, pdf, engine, fails):
    engine.error = CleanError("x") if fails else None
    engine.hold = threading.Event()
    w.add_paths([pdf]); w.add_paths([pdf])
    assert w.statusLine.text() == check.BUSY_TEXT
    engine.hold.set()
    until(lambda: not w.busy)
    assert w.statusLine.text() == "Ready"


def test_the_language_is_not_switched_over_an_unsaved_copy(w, pdf, engine):
    pg = ready(w, pdf)
    w.switch_language("en")
    assert w.isVisible() and pg.copy is not None and "not saved yet" in w.statusLine.text()


@pytest.mark.parametrize("stem", ["a" * 251, "😀" * 125, "x. "])
def test_the_name_of_the_copy_fits(stem):
    name = check.copy_stem(Path(stem + ".pdf"))
    assert name.endswith(".copy") and len((name + " (9999).pdf").encode("utf-16-le")) <= 510


# ---------------------------------------------------------------- picture
def test_a_click_on_an_outline_selects_its_row(w, pdf, engine):
    engine.first = answer(found=[hit(), hit(1, "OTHER", box=(0.5, 0.5, 0.9, 0.9)), hit(1, "AWAY", box=(1.2, 0, 1.4, 1))])
    pg = checked(w, pdf)
    until(lambda: pg.picture.image is not None)
    at = pg.picture.place((0.5, 0.5, 0.9, 0.9)).center()
    QTest.mouseClick(pg.picture, Qt.LeftButton, Qt.NoModifier, at.toPoint())
    assert pg.detail.toPlainText() == "OTHER" and pg.picture.box_at(QPointF(-5, -5)) == -1 and not pg.placeLabel.isVisible()
    pg.nextBtn.click()
    assert pg.placeLabel.isVisible()


def test_only_the_last_page_asked_for_is_drawn(w, pdf, engine):
    pg = checked(w, pdf)
    until(lambda: pg.picture.image is not None)
    pg.show_page(2); pg.show_page(3)
    until(lambda: pg.picture.image is not None)
    assert engine.drawn == [(False, 1), (False, 3)]


def test_a_page_that_cannot_be_drawn_can_be_tried_again(w, pdf, engine, monkeypatch):
    good = runner.page_picture

    def bad(*_a):
        raise CleanError("no")
    monkeypatch.setattr(runner, "page_picture", bad)
    pg = checked(w, pdf)
    until(lambda: pg.retryBtn.isVisible())
    assert pg.picture.message == "Page 1 couldn't be drawn." and pg.primaryBtn.isVisible()
    monkeypatch.setattr(runner, "page_picture", good)
    pg.retryBtn.click()
    until(lambda: pg.picture.image is not None)
    assert not pg.retryBtn.isVisible()


# ---------------------------------------------------------------- text from the file
def test_text_from_a_file_stays_text(w, pdf, engine):
    evil = "<img src='file:///x'>\u202e" + "A" * 400
    engine.first = answer(found=[hit(text=evil)])
    pg = checked(w, pdf)
    row = pg.tree.topLevelItem(0).child(0)
    assert "[U+202E]" in row.text(0) and "\u202e" not in row.text(0) and "<img" not in row.toolTip(0)
    assert "[U+202E]" in pg.detail.toPlainText()


# ---------------------------------------------------------------- the real helper, once
def test_a_real_file_from_check_to_saved_copy(w, tmp_path):
    path = tmp_path / "real.pdf"
    path.write_bytes(make(VISIBLE + show(before="1 g")))
    pg = ready(w, path)
    assert pg.state == "ready", pg.banner.text()
    until(lambda: pg.picture.image is not None)
    pg.primaryBtn.click()
    until(lambda: pg.state == "saved")
    again = runner.inspect_bytes(pg.saved.read_bytes())
    assert not again["found"] and SECRET in str(runner.inspect_bytes(path.read_bytes())["found"])


# ---------------------------------------------------------------- translation
def test_every_text_of_the_page_has_a_translation():
    from shiva.translations.zh_TW import CATALOG
    kinds = (*c.KINDS.values(), c.OTHER_KIND, c.REPLACED, c.LAYER)
    texts = {f"{k}: {x}" for k in kinds for x in ("%1", "(text can't be listed)")}
    texts |= {f"Page{s} %1: {x}" for x in (*c.WHAT.values(), c.ELSEWHERE) for s in ("", "s")} | {f"In {x}: %1" for x in (*c.WHERE.values(), c.ELSEWHERE)}
    for module in (check, c):
        tree = ast.parse(inspect.getsource(module))
        notes = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}                                    # docstrings
        parts = {id(v) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for v in n.values}                   # covered above
        texts |= {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in notes | parts
                  and re.match(r"(⚠ W|[A-Z\"]).* ", n.value) and n.value not in kinds and not n.value.startswith("QLabel#")}
    missing = [x for x in texts if x not in CATALOG and not all(s in CATALOG for s in i18n._SENT.split(x))]
    assert len(texts) > 100 and not missing, missing


def test_the_page_in_chinese(pdf, engine, tmp_path):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    import compile_translations
    compile_translations.build(tmp_path)
    try:
        assert i18n.install("zh_TW", [tmp_path]) == "zh_TW"
        win = MainWindow(); win.resize(1000, 700); win.show()
        pg = checked(win, pdf)
        assert pg.banner.text() == "⚠ 找到隱藏文字。共 2 處，分布於 2 頁。" and pg.primaryBtn.text() == "製作副本" and plain(rows(pg)[0][1][0]) == "被蓋住：IGNORE"
        assert pg.countLabel.text() == "1／2"
        win.close()
    finally:
        i18n.uninstall()
