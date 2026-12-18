"""The Clean results hand their copies to the Encrypt page; shredding a copy is its own choice and its own wording."""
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
    p.show_results([JobResult(src, True, "", created=copy, created_sha256="ab" * 32)], [])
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
    assert e.copies == {m.path_key(copy): "ab" * 32}
    assert e.fileTable.item(0, 4).text() == "Cleaned copy."
    assert QApplication.focusWidget() is e.pwEdit and p.mode == "results"


def test_existing_rows_are_kept_and_the_two_choices_cover_their_own_rows(w, tmp_path):
    keep = tmp_path / "keep.bin"; keep.write_bytes(b"k")
    w.add_paths([keep], "encrypt"); w.wait_for_probes()
    p, _src, copy = _clean_results(w, tmp_path, unclean=False)
    p.encryptCopiesBtn.click()
    e = _enc(w)
    assert [r.path.name for r in e.rows] == ["keep.bin", copy.name]
    assert e.shredCopiesCheck.isVisibleTo(e) and not e.shredCopiesCheck.isChecked() and not e.shredAfterCheck.isChecked()
    assert "originals of the other files" in e.shredAfterCheck.text()
    e.shredAfterCheck.setChecked(True)
    o = e.build_options()
    assert o.shred and not o.shred_copies and o.copies == {str(copy): "ab" * 32}
    e.shredAfterCheck.setChecked(False); e.shredCopiesCheck.setChecked(True); w.wait_for_probes()
    o = e.build_options()
    assert o.shred_copies and not o.shred and o.copies
    e.pwEdit.setText(PW); e.pwConfirmEdit.setText(PW)
    assert e.primaryBtn.text() == "Encrypt 2 items and shred 1..."


def test_the_copies_choice_alone_asks_before_shredding(w, tmp_path, monkeypatch):
    p, _src, copy = _clean_results(w, tmp_path, unclean=False)
    p.encryptCopiesBtn.click()
    e = _enc(w)
    assert not e.shredAfterCheck.isVisibleTo(e)        # only copies are listed
    e.shredCopiesCheck.setChecked(True); w.wait_for_probes()
    e.pwEdit.setText(PW); e.pwConfirmEdit.setText(PW)
    asked = []
    monkeypatch.setattr(w, "confirm_shred", lambda items, notes, changes, opts, tips=None: asked.append(items) or False)
    w.start()
    assert len(asked) == 1 and any(copy.name in i for i in asked[0]) and copy.exists() and not w.busy
    assert m.shred_dialog_text(False, True, 1, shreds="copies")[0] == "Shred 1 cleaned copy after encrypting?"


def test_a_copy_the_options_do_not_list_stops_the_run(w, tmp_path, monkeypatch):
    p, _src, copy = _clean_results(w, tmp_path, unclean=False)
    p.encryptCopiesBtn.click()
    e = _enc(w)
    e.pwEdit.setText(PW); e.pwConfirmEdit.setText(PW)
    opts = e.build_options(); opts.copies = {}; opts.shred = True
    monkeypatch.setattr(w, "confirm_shred", lambda *a, **k: pytest.fail("must refuse first"))
    w.begin_run(e, opts, e.run_rows())
    assert not w.busy and copy.exists() and "could not be matched" in w.statusLine.text()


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


def test_rows_of_a_copy_never_call_it_an_original():
    from pathlib import Path
    r = JobResult(Path("a.cleaned.jpg"), True, "", created=Path("a.cleaned.jpg.age"), original_removed=True,
                  shred_attempted=True)
    row = m.result_row(r, "encrypt", frozenset({"shred"}), copy=True)
    assert "Cleaned copy shredded (best effort)." in row.text and "Original" not in row.text
    assert any(x.startswith("Cleaned copy shredded (best effort): yes") for x in row.details)
    kept = JobResult(Path("a.cleaned.jpg"), True, "", created=Path("a.cleaned.jpg.age"), shred_attempted=True,
                     original_untouched=True)
    row = m.result_row(kept, "encrypt", frozenset({"shred"}), copy=True)
    assert row.status == "Warning" and "Cleaned copy kept (not shredded" in row.text
    assert any("not shredded" in x for x in row.details) and not any("not completely" in x for x in row.details)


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
        assert e.copies == {m.path_key(copy): "ab" * 32} and e.shredCopiesCheck.isVisibleTo(e)
        e.shredCopiesCheck.setChecked(True); new.wait_for_probes()
        assert e.build_options().copies == {str(copy): "ab" * 32}
        new._pool.shutdown(wait=False, cancel_futures=True); new.close()
    finally:
        i18n.uninstall()


def test_a_folder_holding_a_listed_copy_is_not_shredded(w, tmp_path, monkeypatch):
    d = tmp_path / "d"; d.mkdir()
    p, _src, copy = _clean_results(w, d, unclean=False)
    w.add_paths([d], "encrypt"); w.wait_for_probes()
    p.encryptCopiesBtn.click()
    e = _enc(w)
    e.shredAfterCheck.setChecked(True); w.wait_for_probes()
    e.pwEdit.setText(PW); e.pwConfirmEdit.setText(PW)
    monkeypatch.setattr(w, "confirm_shred", lambda *a, **k: pytest.fail("must refuse first"))
    w.start()
    assert not w.busy and copy.exists() and "inside a folder" in w.statusLine.text()


def test_hand_off_into_a_list_of_encrypted_files_switches_to_encrypt(w, tmp_path):
    old = tmp_path / "old.age"; old.write_bytes(b"age-encryption.org/v1")
    w.add_paths([old], "encrypt"); w.wait_for_probes()
    assert w.pages["encrypt"].cryptMode == "decrypt"
    p, _src, copy = _clean_results(w, tmp_path, unclean=False)
    p.encryptCopiesBtn.click()
    e = _enc(w)
    row = next(r for r in e.rows if r.path.name == copy.name)
    assert e.cryptMode == "encrypt" and row.info.status == "Ready" and e.copies


def test_the_confirmation_names_uncleaned_files_whose_metadata_stays(w, tmp_path, monkeypatch):
    p, _src, _copy = _clean_results(w, tmp_path)
    p.includeUncleanCheck.setChecked(True)
    p.encryptCopiesBtn.click()
    e = _enc(w)
    e.shredAfterCheck.setChecked(True); w.wait_for_probes()
    e.pwEdit.setText(PW); e.pwConfirmEdit.setText(PW)
    asked = []
    monkeypatch.setattr(w, "confirm_shred", lambda items, notes, changes, opts, tips=None: asked.append(notes) or False)
    w.start()
    assert len(asked) == 1 and "Not cleaned, metadata stays: notes.bin" in asked[0]
