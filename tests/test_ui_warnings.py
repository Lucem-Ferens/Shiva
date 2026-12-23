"""Warnings carry the word and an icon; one warning is said once; a vanished item is left out; shortcuts say why."""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PIL import Image  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from shiva import jobs, settings  # noqa: E402
from shiva import ui_model as m  # noqa: E402
from shiva.gui import MainWindow  # noqa: E402

QApplication.instance() or QApplication([])


@pytest.fixture
def w(monkeypatch, tmp_path):
    from shiva import storage
    monkeypatch.setattr(storage, "assess", lambda p: storage.StorageInfo(p, drive_kind="hdd", filesystem="exFAT"))
    monkeypatch.setenv("SHIVA_SETTINGS_DIR", str(tmp_path / "settings"))
    win = MainWindow(); win.nav["clean"].setChecked(True)
    yield win
    win._pool.shutdown(wait=False, cancel_futures=True)


def mk(tmp_path: Path, name: str, data: bytes = b"data") -> Path:
    p = tmp_path / name; p.write_bytes(data); return p


def run_and_wait(win, timeout=30.0):
    win.start()
    end = time.monotonic() + timeout
    while win.busy and time.monotonic() < end:
        QApplication.processEvents(); time.sleep(0.01)
    assert not win.busy


def jr(path, **kw):
    kw.setdefault("ok", True); kw.setdefault("message", "msg")
    return jobs.JobResult(path, **kw)


# ---------------------------------------------------------------- the word and an icon
def test_short_passphrase_warning_has_the_word_and_the_icon():
    assert m.SHORT_PW_WARNING.startswith("⚠ Warning:")


# ---------------------------------------------------------------- one warning, once
def test_identical_notes_and_the_repeating_reason_are_shown_once():
    note = "The rotation tag was removed."
    r = jr(Path("C:/x/a.txt"), created=Path("C:/x/a.txt.age"), warnings=[note, note, "Other."],
           message=f"Encrypted and verified. {note} {note} Other.")
    rr = m.result_row(r, "encrypt")
    assert rr.details.count(f"Note: {note}") == 1
    assert [x for x in rr.technical + rr.details if x.startswith("Reason:")] == ["Reason: Encrypted and verified."]
    only_notes = jr(Path("C:/x/a.txt"), created=Path("C:/x/a.txt.age"), warnings=[note], message=note)
    rr = m.result_row(only_notes, "encrypt")
    assert not [x for x in rr.technical + rr.details if x.startswith("Reason:")]


# ---------------------------------------------------------------- an item that vanished
def test_not_found_row_in_the_model():
    info = m.RowInfo("Not found", "File or folder not found.", False)
    rr = m.skipped_row(Path("x"), info, None)
    assert rr.status == "Not found"
    assert m.skipped_row(Path("x"), m.RowInfo("Not supported", "n", False), None).status == "Skipped"
    assert m.summary_text(["Done", "Not found"]) == "1 done, 1 not found."
    assert m.summary_level(["Done", "Not found"]) == "warning"


# ---------------------------------------------------------------- settings
def test_apply_appears_with_a_new_language(w):
    w.nav["settings"].setChecked(True)
    pg = w.settingsPage
    assert pg.applyBtn.isHidden() and pg.languageNote.isHidden()      # nothing to apply, nothing to say
    pg.languageRadios["zh_TW"].setChecked(True)
    assert not pg.applyBtn.isHidden() and pg.applyBtn.isEnabled() and not pg.languageNote.isHidden()


def test_radio_follows_the_saved_state_after_reset(w):
    settings.save("language", "en")
    w.nav["settings"].setChecked(True)
    pg = w.settingsPage
    pg.languageRadios["en"].setChecked(True)
    pg._saved = "en"
    pg.resetBtn.click()
    assert settings.load() == {} and pg.selected() == "system"
    assert pg.applyBtn.isHidden()


# ---------------------------------------------------------------- shortcuts that do nothing say why
def test_shortcuts_that_do_nothing_say_why(w):
    w.pick_folder()                                   # Clean page: no folders
    assert w.statusLine.text() == "Folders can't be cleaned yet."
    w.nav["settings"].setChecked(True)
    w.pick_folder()
    assert w.statusLine.text().startswith("Files can't be added here.")
    w.nav["clean"].setChecked(True)
    w.busy = True
    for call in (w.pick_files, w.pick_folder, w._press_primary, lambda: w._ctrl_tab("encrypt")):
        w.set_status("x"); call()
        assert w.statusLine.text() == "Wait for the current run to finish."
    w.busy = False


def test_raw_age_output_is_a_technical_detail():
    jr = jobs.JobResult(Path("x.age"), False, "age: error: incorrect passphrase", error_kind="error",
                        error_code="age_failed")
    rr = m.result_row(jr, "encrypt")
    assert not any("age: error" in d for d in rr.details) and any("age: error" in d for d in rr.technical)



def test_retry_lists_only_the_files_that_failed_to_decrypt(w, tmp_path):
    good, other = tmp_path / "a.txt", tmp_path / "b.txt"
    good.write_bytes(b"a" * 100); other.write_bytes(b"b" * 100)
    jobs.run_jobs([good], "first password here")
    jobs.run_jobs([other], "second password here")
    good.unlink(); other.unlink()
    w.set_tab("encrypt")
    p = w.pages["encrypt"]
    w.add_paths([tmp_path / "a.txt.age", tmp_path / "b.txt.age"], "encrypt")
    assert w.wait_for_probes()
    p.pwEdit.setText("first password here")
    p.primaryBtn.click()
    end = time.monotonic() + 30
    while w.busy and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.01)
    assert p.mode == "results" and not p.retryBtn.isHidden()
    p.set_crypt_mode("encrypt")      # moving the switch over the results must not disarm the button
    p.retryBtn.click()
    assert p.mode == "list" and [r.path.name for r in p.rows] == ["b.txt.age"] and p.cryptMode == "decrypt"
    assert p.pwEdit.text() == ""        # the password typed for the failed run is not kept


def test_encrypt_failure_keeps_the_age_reason_where_the_row_points():
    jr = jobs.JobResult(Path("x.txt"), False, "age: error: no room", error_kind="error")
    rr = m.result_row(jr, "encrypt")
    assert "for details" in rr.text and any("age: error" in d for d in rr.details)


def _png(tmp_path, name):
    f = tmp_path / name; Image.new("RGB", (8, 8), "red").save(f)
    return f


def test_vanished_item_is_marked_and_left_out_of_the_run(w, tmp_path):
    a, b, c = (_png(tmp_path, n) for n in ("a.png", "b.png", "c.png"))
    w.add_paths([a, b, c]); w.wait_for_probes()
    p = w.pages["clean"]
    assert [r.info.status for r in p.rows] == ["Ready"] * 3
    b.unlink(); c.unlink()
    p.start()
    assert w.statusLine.text().startswith("2 files not found and left out of the run.")
    end = time.monotonic() + 30
    while w.busy and time.monotonic() < end:
        QApplication.processEvents(); time.sleep(0.01)
    t = p.resultTable
    assert not w.busy and t.rowCount() == 3
    assert t.item(1, 0).text().endswith("Not found") and "Skipped" not in t.item(1, 0).text()
    assert "2 not found" in p.resultBanner.text()


def test_all_items_vanished_starts_nothing_and_says_so(w, tmp_path):
    a = _png(tmp_path, "a.png")
    w.add_paths([a]); w.wait_for_probes()
    a.unlink()
    w.pages["clean"].start()
    assert not w.busy and w.statusLine.text().startswith("1 file not found.")
    assert w.pages["clean"].rows[0].info.status == "Not found"


# ---------------------------------------------------------------- adding on the results page
def test_adding_to_results_says_they_were_cleared(w, tmp_path):
    a, b, c = (_png(tmp_path, n) for n in ("a.png", "b.png", "c.png"))
    w.add_paths([a]); w.wait_for_probes()
    run_and_wait(w)
    p = w.pages["clean"]
    assert p.mode == "results"
    w.add_paths([a])                      # nothing new (it is already listed): the results stay
    assert p.mode == "results" and "already in the list" in w.statusLine.text()
    w.add_paths([b, c])
    assert p.mode == "list" and [r.path for r in p.rows][-2:] == [b, c]
    assert w.statusLine.text().startswith("Previous results cleared.") and "2 files added" in w.statusLine.text()
