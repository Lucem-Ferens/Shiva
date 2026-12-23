"""Page layout: the options leave the screen during a run and its results (without changing what the run does), the
tables keep their rows and never scroll sideways, and the passphrase block and the button reason stay visible."""
import os
from dataclasses import asdict

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"
pytest.importorskip("PySide6")

from PIL import Image  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from shiva import storage  # noqa: E402
from shiva.gui import MainWindow  # noqa: E402
from shiva.jobs import JobResult  # noqa: E402

QApplication.instance() or QApplication([])


@pytest.fixture
def win(monkeypatch):
    monkeypatch.setattr(storage, "assess", lambda p: storage.StorageInfo(p, drive_kind="hdd", filesystem="exFAT"))
    w = MainWindow(); w.nav["clean"].setChecked(True)
    yield w
    w._pool.shutdown(wait=False, cancel_futures=True)


def _show(w, size):
    w.resize(*size); w.show(); QApplication.processEvents(); QApplication.processEvents()


def _jpeg(tmp_path):
    f = tmp_path / "a.jpg"; Image.new("RGB", (8, 8), "red").save(f, "JPEG")
    return f


def _files(tmp_path, n):
    out = []
    for i in range(n):
        f = tmp_path / f"item-{i}.bin"; f.write_bytes(b"x" * (i + 1)); out.append(f)
    return out


def test_a_run_started_with_options_ticked_is_the_same_with_the_container_hidden(win, tmp_path):
    w = win; _show(w, (960, 640))
    out = tmp_path / "out"; out.mkdir()
    w.set_tab("encrypt"); p = w.pages["encrypt"]
    w.add_paths(_files(tmp_path, 2), "encrypt"); w.wait_for_probes()
    p.shredAfterCheck.setChecked(True); p.outCheck.setChecked(True); p.outEdit.setText(str(out))
    p.pwEdit.setText("correct horse battery"); p.pwConfirmEdit.setText("correct horse battery")
    before, steps_before = asdict(p.build_options()), p.steps()
    assert before["shred"] and before["out_dir"] == out and before["encrypt"]
    assert not p.optionsScroll.isHidden()
    p.set_running(p.run_rows())
    assert p.optionsScroll.isHidden()
    assert asdict(p.build_options()) == before and p.steps() == steps_before and asdict(p._run_opts) == before
    p._stop_ticker()
    p.show_results([JobResult(r.path, True, "", created=tmp_path / (r.path.name + ".age")) for r in p.run_rows()], [])
    assert p.optionsScroll.isHidden() and p.mode == "results"
    assert asdict(p.build_options()) == before
    p.back_to_list()
    assert not p.optionsScroll.isHidden()
    assert asdict(p.build_options()) == before and p.shredAfterCheck.isChecked() and p.outCheck.isChecked()


def test_results_table_does_not_scroll_sideways_and_shows_rows(win, tmp_path):
    w = win; _show(w, (960, 640))
    w.set_tab("clean"); p = w.pages["clean"]
    files = _files(tmp_path, 4)
    w.add_paths(files, "clean"); w.wait_for_probes()
    p.set_running([r for r in p.rows]); p._stop_ticker()
    p.show_results([JobResult(f, True, "", created=tmp_path / (f.name + ".out"), removed=["x"]) for f in files], [])
    QApplication.processEvents()
    t = p.resultTable
    assert t.horizontalScrollBar().maximum() == 0
    assert t.viewport().height() >= 3 * 36
    assert t.columnWidth(0) + t.columnWidth(1) + t.columnWidth(2) + t.columnWidth(3) <= t.viewport().width() + 1


def test_encrypt_passphrase_block_is_visible_without_scrolling_at_the_default_size(win, tmp_path):
    w = win; _show(w, (960, 640))
    w.set_tab("encrypt"); p = w.pages["encrypt"]
    w.add_paths(_files(tmp_path, 3), "encrypt"); w.wait_for_probes()
    p.pwEdit.setText("correct horse battery"); p.pwConfirmEdit.setText("correct horse batterX")
    QApplication.processEvents(); QApplication.processEvents()
    vp = p.optionsScroll.viewport()
    for wd in (p.pwEdit, p.pwConfirmEdit, p.lostPwNotice):
        assert wd.isVisibleTo(p)
        assert wd.mapTo(vp, wd.rect().bottomLeft()).y() <= vp.height(), wd
    assert p.reasonLabel.isVisibleTo(p) and "do not match" in p.reasonLabel.text()


def test_primary_button_and_reason_stay_visible_at_the_minimum_size(win, tmp_path):
    w = win; _show(w, (720, 440))
    w.set_tab("encrypt"); p = w.pages["encrypt"]
    w.add_paths(_files(tmp_path, 8), "encrypt"); w.wait_for_probes()
    p.pwEdit.setText("correct horse battery"); p.pwConfirmEdit.setText("correct")
    QApplication.processEvents(); QApplication.processEvents()
    for wd in (p.primaryBtn, p.reasonLabel):
        assert wd.isVisibleTo(p) and p.rect().contains(wd.geometry())
    assert p.view.height() >= 100
    assert p.primaryBtn.width() < p.width() // 2          # compact, not stretched across the page


def test_output_folder_row_is_indented_under_its_check_box(win, tmp_path):
    w = win; _show(w, (960, 640))
    w.set_tab("clean"); p = w.pages["clean"]
    f = tmp_path / "a.png"
    from PIL import Image
    Image.new("RGB", (8, 8)).save(f)
    w.add_paths([f], "clean"); w.wait_for_probes()
    p.outCheck.setChecked(True); QApplication.processEvents()
    x_check = p.outCheck.mapTo(p, p.outCheck.rect().topLeft()).x()
    x_edit = p.outEdit.mapTo(p, p.outEdit.rect().topLeft()).x()
    assert x_edit >= x_check + 20


def test_spare_height_is_not_spread_into_the_mode_row_or_between_password_rows(win, tmp_path):
    w = win; _show(w, (953, 760))
    w.set_tab("encrypt"); p = w.pages["encrypt"]
    w.add_paths(_files(tmp_path, 1), "encrypt"); w.wait_for_probes()
    p.modeDecBtn.click(); QApplication.processEvents()
    assert p.modeBox.height() <= p.modeBox.sizeHint().height() + 4          # a tall gap used to open around the radio row
    p.modeEncBtn.click(); p.credPasswordRadio.click(); QApplication.processEvents()
    p.credKeysRadio.click(); QApplication.processEvents()
    p.credPasswordRadio.click(); QApplication.processEvents()
    gap = p.pwConfirmEdit.mapTo(p.pwBlock, p.pwConfirmEdit.rect().topLeft()).y() - \
        p.pwEdit.mapTo(p.pwBlock, p.pwEdit.rect().bottomLeft()).y()
    assert gap < 120      # the password block sat in a stack as tall as the key panel and its rows drifted apart


def test_status_text_lines_up_with_the_page_content(win):
    w = win; _show(w, (953, 662))
    w.set_status('Added 1 item.')
    page = w.pages['clean']
    assert w.statusLine.mapTo(page, w.statusLine.rect().topLeft()).x() == page.pageTitle.mapTo(page, page.pageTitle.rect().topLeft()).x()


@pytest.mark.parametrize("size", [(960, 640), (720, 440)])
def test_clean_count_line_and_limits_order(win, tmp_path, size):
    w = win; _show(w, size)
    w.set_tab("clean"); p = w.pages["clean"]
    w.add_paths([_jpeg(tmp_path), *_files(tmp_path, 1)], "clean"); w.wait_for_probes()
    QApplication.processEvents(); QApplication.processEvents()
    assert p.primaryBtn.text() == "Clean metadata"
    assert p.readyLabel.isVisibleTo(p) and p.readyLabel.text() == "1 file ready to clean. 1 can't be cleaned."
    assert not p.reasonLabel.isVisibleTo(p) and p.reason() is None
    assert p.rect().contains(p.primaryBtn.geometry()) and p.rect().contains(p.readyLabel.geometry())
    assert p.view.height() >= 100
    lay = p.noteLabel.parentWidget().layout()
    order = [lay.indexOf(x) for x in (p.moreCard, p.outCard, p.noteLabel)]
    assert order == sorted(order) and min(order) >= 0
    assert p.moreCard.isAncestorOf(p.reencodeHint)      # the default re-save is a state of the format card
    p.set_running(p.run_rows()); assert not p.readyLabel.isVisibleTo(p)
    p._stop_ticker()


def test_clean_count_line_gives_way_to_the_reason(win, tmp_path):
    w = win; _show(w, (960, 640))
    p = w.pages["clean"]
    w.add_paths(_files(tmp_path, 2), "clean"); w.wait_for_probes()
    assert p.reasonLabel.isVisibleTo(p) and not p.readyLabel.isVisibleTo(p)


def test_clean_tab_walk_follows_the_visual_order(win, tmp_path):
    w = win; _show(w, (960, 640))
    p = w.pages["clean"]
    w.add_paths([_jpeg(tmp_path)], "clean"); w.wait_for_probes()
    p.moreOptionsRow.setChecked(True); QApplication.processEvents()
    w.activateWindow(); p.fileTable.setFocus(); QApplication.processEvents()
    seen = []
    for _ in range(12):
        QTest.keyClick(QApplication.focusWidget(), Qt.Key_Tab); QApplication.processEvents()
        seen.append(QApplication.focusWidget())
        if seen[-1] is p.primaryBtn:
            break
    assert seen[-1] is p.primaryBtn
    stops = [x for x in (p.moreOptionsRow, p.keepQualityCheck, p.outCheck, p.primaryBtn) if x in seen]
    assert [seen.index(x) for x in stops] == sorted(seen.index(x) for x in stops) and len(stops) == 4


def test_a_run_keeps_shred_when_the_box_was_unticked_before_it_started(win, tmp_path):
    w = win; _show(w, (960, 640))
    w.set_tab("encrypt"); p = w.pages["encrypt"]
    w.add_paths(_files(tmp_path, 1), "encrypt"); w.wait_for_probes()
    opts = p.build_options(); opts.shred = True      # the box is already unticked, as after a key file re-locks
    p.set_running(p.run_rows(), opts)
    p._stop_ticker()
    assert p._run_steps == {"encrypt", "shred"} and p._run_ticked == {"shred"}


def test_a_run_is_shown_with_the_options_it_started_with(win, tmp_path):
    w = win; _show(w, (960, 640))
    w.set_tab("encrypt"); p = w.pages["encrypt"]
    w.add_paths(_files(tmp_path, 1), "encrypt"); w.wait_for_probes()
    opts = p.build_options(); opts.pdf_categories = {"x": ["info"]}
    p.set_running(p.run_rows(), opts)
    assert p._run_opts is opts and p._run_steps == {"encrypt"}
    p.shredAfterCheck.setChecked(True)          # a later change must not reach the finished run's views
    p._stop_ticker()
    p.show_results([JobResult(p._run_rows[0].path, True, "", created=tmp_path / "item-0.bin.age")], [])
    assert p._results[0][0].status == "Done"


def test_results_card_keeps_its_height_in_a_short_window(win, tmp_path):
    w = win; _show(w, (720, 440))
    w.set_tab("clean"); p = w.pages["clean"]
    jpg, other = _jpeg(tmp_path), _files(tmp_path, 1)[0]
    w.add_paths([jpg, other], "clean"); w.wait_for_probes(); QApplication.processEvents()
    p.set_running(p.run_rows()); p._stop_ticker()
    p.show_results([JobResult(jpg, True, "", created=tmp_path / "a.cleaned.jpg", created_sha256="ab" * 32)], [])
    QApplication.processEvents(); QApplication.processEvents()
    assert p.nextCard.isVisibleTo(p) and not p.nextTimeLabel.isVisibleTo(p)     # advice for next time gives way
    assert p.nextCard.height() >= p.nextCard.minimumSizeHint().height()
    assert p.view.geometry().contains(p.nextCard.mapTo(p.view, p.nextCard.rect().bottomRight()))   # nothing cut off
    assert p.resultTable.viewport().height() > 0
    p.setFixedHeight(640); QApplication.processEvents()
    assert p.nextTimeLabel.isVisibleTo(p)       # a tall window shows it again


def test_encrypt_repeat_field_is_visible_without_scrolling_at_the_minimum_size(win, tmp_path):
    w = win; _show(w, (720, 440))
    w.set_tab("encrypt"); p = w.pages["encrypt"]
    w.add_paths(_files(tmp_path, 4), "encrypt"); w.wait_for_probes()
    p.pwEdit.setText("correct horse battery"); p.pwConfirmEdit.setText("")
    QApplication.processEvents(); QApplication.processEvents()
    vp = p.optionsScroll.viewport()
    for wd in (p.pwEdit, p.pwConfirmEdit):
        assert wd.mapTo(vp, wd.rect().bottomLeft()).y() <= vp.height(), wd
    assert p.pwConfirmEdit.mapTo(p, p.pwConfirmEdit.rect().topLeft()).y() == p.pwEdit.mapTo(p, p.pwEdit.rect().topLeft()).y()
    assert p.modeBox.mapTo(p, p.modeBox.rect().topLeft()).y() < p.pageTitle.geometry().bottom()     # the switch is in the title row
    w._set_busy(True)
    assert not p.modeBox.isEnabled()          # outside the body, so it is switched off on its own
    w._set_busy(False)
    assert p.modeBox.isEnabled()
