"""The Clean results hand their copies to the Encrypt page, which never calls a copy an original."""
import os
import time

import pytest
from PIL import Image

os.environ["QT_QPA_PLATFORM"] = "offscreen"
pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from shiva import agecli, creds, storage  # noqa: E402
from shiva import ui_model as m  # noqa: E402
from shiva.gui import MainWindow, onepass  # noqa: E402
from shiva.jobs import JobResult  # noqa: E402

QApplication.instance() or QApplication([])
PW = "correct horse battery"
class _NoPassword:
    """The generator window, closed without a password."""
    DialogCode = onepass.QDialog.DialogCode

    def __init__(self, *a, **k):
        pass

    def exec(self):
        return self.DialogCode.Rejected

    def deleteLater(self):
        pass


needs_age = pytest.mark.skipif(not (agecli.bin_dir() / "age.exe").is_file(), reason="age binaries absent")


@pytest.fixture
def w(monkeypatch):
    monkeypatch.setattr(storage, "assess", lambda p: storage.StorageInfo(p, drive_kind="hdd", filesystem="exFAT"))
    win = MainWindow()
    win.resize(960, 640); win.show(); QApplication.processEvents()
    yield win
    win._pool.shutdown(wait=False, cancel_futures=True)


def _clean_results(w, tmp_path, unclean=True):
    """A finished plain Clean run, without running it: one saved copy and, if asked, one file it can't clean."""
    src = tmp_path / "a.jpg"; Image.new("RGB", (8, 8), "red").save(src, "JPEG")
    copy = tmp_path / "a.cleaned.jpg"; Image.new("RGB", (8, 8), "blue").save(copy, "JPEG")
    files = [src]
    if unclean:
        other = tmp_path / "notes.bin"; other.write_bytes(b"x")
        files.append(other)
    p = w.pages["clean"]
    w.add_paths(files, "clean"); w.wait_for_probes()
    p.set_running(p.run_rows()); p._stop_ticker()
    p.show_results([JobResult(src, True, "", created=copy)], [])
    return p, src, copy


def _enc(w):
    w.wait_for_probes(); QApplication.processEvents()
    return w.pages["encrypt"]


def test_card_appears_only_when_a_copy_was_saved(w, tmp_path):
    p, _src, _copy = _clean_results(w, tmp_path)
    assert p.nextCard.isVisibleTo(p) and p.nextBody.text() == "This run saved 1 cleaned copy without encryption."
    assert p.includeUncleanCheck.isVisibleTo(p) and not p.includeUncleanCheck.isChecked()
    assert not p.nextUncleanHint.isVisibleTo(p) and p.encryptCopiesBtn.text() == "Encrypt copies..."
    p.includeUncleanCheck.setChecked(True)
    assert p.nextUncleanHint.isVisibleTo(p) and p.encryptCopiesBtn.text() == "Encrypt files..."
    p.back_to_list()
    p.set_running(p.run_rows()); p._stop_ticker()
    p.show_results([JobResult(r.path, False, "no") for r in p.run_rows()], [])
    assert not p.nextCard.isVisibleTo(p)


@pytest.mark.parametrize("include", [False, True])
def test_hand_off_lists_the_copies_and_marks_them(w, tmp_path, include):
    p, _src, copy = _clean_results(w, tmp_path)
    p.includeUncleanCheck.setChecked(include)
    p.encryptCopiesBtn.click()
    e = _enc(w)
    names = [r.path.name for r in e.rows]
    assert w.current_tab() == "encrypt" and names == [copy.name] + (["notes.bin"] if include else [])
    assert e.copies == {m.path_key(copy)}
    assert e.fileTable.item(0, 4).text() == "Cleaned copy."
    assert QApplication.focusWidget() is e.pwEdit and p.mode == "results"


def test_the_mark_stays_while_listed_and_goes_with_the_row(w, tmp_path):
    p, _src, copy = _clean_results(w, tmp_path, unclean=False)
    p.encryptCopiesBtn.click()
    e = _enc(w)
    e.set_running(e.run_rows()); e._stop_ticker()
    e.show_results([JobResult(copy, False, "no")], [])
    e.back_to_list(); w.wait_for_probes()
    assert e.copies and e.fileTable.item(0, 4).text() == "Cleaned copy."
    e.fileTable.selectRow(0); e.remove_selected()
    assert not e.copies


def _photo(tmp_path):
    f = tmp_path / "a.jpg"
    exif = Image.Exif(); exif[0x010F] = "TestCam"
    Image.new("RGB", (16, 16), (1, 2, 3)).save(f, "JPEG", exif=exif.tobytes())
    return f


def _finish(w, timeout=60.0):
    end = time.monotonic() + timeout
    while w.busy and time.monotonic() < end:
        QApplication.processEvents(); time.sleep(0.01)
    assert not w.busy


@needs_age
def test_one_pass_writes_only_the_encrypted_file_and_offers_no_card(w, tmp_path, monkeypatch):
    f = _photo(tmp_path); before = f.read_bytes()
    other = tmp_path / "notes.bin"; other.write_bytes(b"x")
    w.add_paths([f, other], "clean"); w.wait_for_probes()
    asked = []
    monkeypatch.setattr(w, "ask_clean_encrypt", lambda n, skipped, notes: asked.append((n, skipped)) or PW)
    p = w.pages["clean"]
    assert p.moreCleanBtn.isEnabled() and p.cleanEncryptAction.text() == "Clean and encrypt..."
    p.cleanEncryptAction.trigger(); _finish(w)
    assert asked == [(1, 1)]
    assert sorted(x.name for x in tmp_path.iterdir()) == ["a.cleaned.jpg.age", "a.jpg", "notes.bin"]
    assert f.read_bytes() == before and not p.nextCard.isVisibleTo(p) and not p.moreCleanBtn.isVisibleTo(p)
    assert "Cleaned, encrypted and verified." in p.resultTable.item(0, 2).text()
    p.back_to_list()
    assert p.moreCleanBtn.isVisibleTo(p)


def test_cancelling_the_one_pass_window_writes_nothing(w, tmp_path, monkeypatch):
    f = _photo(tmp_path)
    w.add_paths([f], "clean"); w.wait_for_probes()
    monkeypatch.setattr(w, "ask_clean_encrypt", lambda *a: None)
    w.pages["clean"].start_one_pass()
    assert not w.busy and [x.name for x in tmp_path.iterdir()] == ["a.jpg"]
    assert w.statusLine.text() == "Cancelled. Nothing was changed."


def test_one_pass_window_needs_a_repeated_password_and_empties_its_fields(w):
    d = onepass.CleanEncryptDialog(w, 2, 0, [])
    assert not d.okBtn.isEnabled() and d.reasonLabel.text() == "Enter a password."
    d.pwEdit.setText(PW)
    assert d.reasonLabel.text() == "Repeat the password."
    d.confirmEdit.setText(PW)
    assert d.okBtn.isEnabled() and d.okBtn.text() == "Clean and encrypt 2 files"
    d.accept()
    assert not d.pwEdit.text() and not d.confirmEdit.text()
    assert d.take_credential() == PW and d.take_credential() is None


def test_one_pass_window_says_verified_only_with_a_key_file(w):
    d = onepass.CleanEncryptDialog(w, 1, 0, [])
    assert d.checkLine.isHidden()
    d.keysRadio.setChecked(True)
    assert d.checkLine.text() == "Without your key file, the results are not verified." and not d.okBtn.isEnabled()
    d.reject()


@pytest.mark.parametrize("button", ["cancelBtn", "generateBtn"])
def test_enter_on_another_button_never_starts_the_one_pass(w, monkeypatch, button):
    monkeypatch.setattr(onepass, "PasswordGeneratorDialog", _NoPassword)
    d = onepass.CleanEncryptDialog(w, 1, 0, [])
    d.show(); d.pwEdit.setText(PW); d.confirmEdit.setText(PW)
    b = getattr(d, button); b.setFocus(); QApplication.processEvents()
    QTest.keyClick(b, Qt.Key_Return); QApplication.processEvents()
    assert d.result() != d.DialogCode.Accepted and d.take_credential() is None
    d.reject()


def test_enter_in_the_key_panel_never_starts_the_one_pass(w):
    d = onepass.CleanEncryptDialog(w, 1, 0, [])
    d.show(); d.keysRadio.setChecked(True)
    d.okBtn.setEnabled(True)        # as when unlocking has just made the window complete
    for edit in (d.keyPanel.recipientEdit, d.keyPanel.recipientTable, d.keyPanel.keyFile.keyPwEdit):
        edit.setVisible(True); edit.setFocus(); QApplication.processEvents()
        assert edit.hasFocus()
        d.okBtn.setEnabled(True)
        QTest.keyClick(edit, Qt.Key_Return); QApplication.processEvents()
        assert d.isVisible() and d.result() != d.DialogCode.Accepted
    d.reject()


def test_key_panel_messages_show_in_the_window(w):
    d = onepass.CleanEncryptDialog(w, 1, 0, [])
    d.keyPanel.status.emit("Added 1 key.")
    assert d.statusLabel.text() == "Added 1 key." and not d.statusLabel.isHidden()
    d.reject()


@needs_age
@pytest.mark.parametrize("with_identity", [True, False])
def test_one_pass_to_keys_from_the_page(w, tmp_path, monkeypatch, with_identity):
    ident = agecli.generate_identity(False)
    keys = creds.Keys(agecli.identity_recipients(ident), ident if with_identity else None)
    f = _photo(tmp_path)
    w.add_paths([f], "clean"); w.wait_for_probes()
    monkeypatch.setattr(w, "ask_clean_encrypt", lambda *a: keys)
    p = w.pages["clean"]
    p.start_one_pass(); _finish(w)
    text = p.resultTable.item(0, 2).text()
    assert (tmp_path / "a.cleaned.jpg.age").exists() and "Saved as" in text
    assert ("Not verified" in text) is not with_identity


def test_a_copy_deleted_after_the_run_is_counted_not_listed(w, tmp_path):
    p, _src, copy = _clean_results(w, tmp_path, unclean=False)
    copy.unlink()
    p.encryptCopiesBtn.click()
    assert not _enc(w).rows and "1 file not found." in w.statusLine.text()


def test_the_mark_survives_a_language_switch(w, tmp_path, monkeypatch):
    from shiva import i18n, settings
    monkeypatch.setattr(settings, "save", lambda *a: True)
    p, _src, copy = _clean_results(w, tmp_path, unclean=False)
    p.encryptCopiesBtn.click()
    _enc(w)
    try:
        new = w.switch_language("en")
        from shiva.gui import window
        new = window._KEEP[-1]
        e = _enc(new)
        assert e.copies == {m.path_key(copy)} and e.fileTable.item(0, 4).text() == "Cleaned copy."
        new._pool.shutdown(wait=False, cancel_futures=True); new.close()
    finally:
        i18n.uninstall()


def test_hand_off_into_a_list_of_encrypted_files_switches_to_encrypt(w, tmp_path):
    old = tmp_path / "old.age"; old.write_bytes(b"age-encryption.org/v1")
    w.add_paths([old], "encrypt"); w.wait_for_probes()
    assert w.pages["encrypt"].cryptMode == "decrypt"
    p, _src, copy = _clean_results(w, tmp_path, unclean=False)
    p.encryptCopiesBtn.click()
    e = _enc(w)
    row = next(r for r in e.rows if r.path.name == copy.name)
    assert e.cryptMode == "encrypt" and row.info.status == "Ready" and e.copies


def test_rows_already_listed_are_kept(w, tmp_path):
    keep = tmp_path / "keep.bin"; keep.write_bytes(b"k")
    w.add_paths([keep], "encrypt"); w.wait_for_probes()
    p, _src, copy = _clean_results(w, tmp_path, unclean=False)
    p.encryptCopiesBtn.click()
    e = _enc(w)
    assert [r.path.name for r in e.rows] == ["keep.bin", copy.name]
    e.pwEdit.setText(PW); e.pwConfirmEdit.setText(PW)
    assert e.primaryBtn.text() == "Encrypt 2 items"


def test_rows_of_a_copy_never_call_it_an_original():
    from pathlib import Path
    r = JobResult(Path("a.cleaned.jpg"), True, "", created=Path("a.cleaned.jpg.age"))
    assert "Cleaned copy kept." in m.result_row(r, "encrypt", copy=True).text
    bad = m.result_row(JobResult(Path("a.cleaned.jpg"), False, "x", error_kind="error"), "encrypt", copy=True)
    assert "Cleaned copy unchanged." in bad.text and "Original" not in bad.text


@needs_age
def test_an_encrypted_copy_and_its_original_stay_and_the_banner_says_so_once(w, tmp_path):
    p, src, copy = _clean_results(w, tmp_path, unclean=False)
    before = src.read_bytes(), copy.read_bytes()
    p.encryptCopiesBtn.click()
    e = _enc(w)
    e.pwEdit.setText(PW); e.pwConfirmEdit.setText(PW)
    w.start(); _finish(w)
    assert (tmp_path / "a.cleaned.jpg.age").exists() and (src.read_bytes(), copy.read_bytes()) == before
    assert e.resultBanner.text().count(m.KEPT_NOTE) == 1


@pytest.mark.parametrize("where", ["clean", "encrypt", "check"])
def test_a_run_never_removes_a_listed_file_that_it_leaves_out(w, tmp_path, where):
    from shiva import folder
    left = tmp_path / ".Docs.shiva-part"; left.mkdir(); (left / folder.MARKER).write_bytes(b"m")
    kept = left / "x.bin"; kept.write_bytes(b"no known format")
    img = tmp_path / "a.jpg"
    Image.new("RGB", (16, 16)).save(img, comment=b"note")
    w.set_tab(where)
    if where == "check":
        w.checkPage._check = lambda path: None      # opened, and its check has not ended
    w.add_paths([kept])
    w.set_tab("clean"); w.add_paths([img]); w.wait_for_probes(); QApplication.processEvents()
    w.start(); _finish(w)
    assert (tmp_path / "a.cleaned.jpg").exists() and kept.read_bytes() == b"no known format"
