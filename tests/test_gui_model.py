"""Qt-free rules of the window (src/shiva/ui_model.py)."""
from pathlib import Path

import pytest

from shiva import ui_model as m
from shiva.jobs import JobResult


@pytest.mark.parametrize("pw,pw2,ok,reason,match,warn", [
    ("", "", False, "Enter a password.", "", ""),                                     # A
    ("12345", "", False, "Repeat the password.", "", m.SHORT_PW_WARNING),              # B: warns, no length block
    ("abcdefghi", "", False, "Repeat the password.", "", ""),                          # C
    ("abcdefghijklmn", "abcdefghijkl", False, "",
     "\u2717 Passwords do not match", ""),                                             # D
    ("abcdefghi", "abcdefghi", True, None, "\u2713 Passwords match", ""),              # E
    ("correct horse battery", "correct horse battery", True, None, "\u2713 Passwords match", ""),   # F
    ("short", "short", True, None, "\u2713 Passwords match", m.SHORT_PW_WARNING),      # short + same: allowed
])
def test_pw_state_encrypting(pw, pw2, ok, reason, match, warn):
    s = m.pw_state(pw, pw2, encrypting=True)
    assert (s.ok, s.reason, s.match_text, s.warning) == (ok, reason, match, warn)
    assert s.show_confirm


def test_pw_state_decrypt_only_has_no_length_or_confirm_rule():
    s = m.pw_state("x", "", encrypting=False, decrypting=True)
    assert s.ok and not s.show_confirm and s.warning == "" and s.strength_text == ""
    assert not m.pw_state("", "", encrypting=False, decrypting=True).ok
    assert m.pw_state("", "", encrypting=False, decrypting=False).ok     # nothing to encrypt or decrypt
    assert not m.pw_state("x", "", encrypting=True, decrypting=True).ok   # mixed list uses the encrypt rule


def test_strength_text_is_length_only_and_never_a_strength_word():
    assert m.pw_state("", "", True).strength_text == ""
    assert m.pw_state("a", "", True).strength_text == "Length: 1 character"
    for pw in ("Password12345678", "aaaaaaaaaaaa", "correct horse battery staple"):
        t = m.pw_state(pw, "", True).strength_text
        assert t == f"Length: {len(pw)} characters"
        assert not any(w in t.lower() for w in ("weak", "strong", "fair", "safe", "guess"))


def _f(name="a.jpg", **kw):
    f = m.Facts(Path(name), probed=True, classified=True, fmt_status="supported", fmt="jpeg", size=10)
    for k, v in kw.items():
        setattr(f, k, v)
    return f


def test_encrypt_page_mode_switch():
    age, txt = _f("x.age", is_age=True), _f("x.txt")
    assert m.row_info(age, "encrypt", mode="decrypt").action == "decrypt"
    assert m.row_info(txt, "encrypt", mode="encrypt").action == "encrypt"
    wrong_dec = m.row_info(txt, "encrypt", mode="decrypt")
    assert not wrong_dec.run and "Not an .age file" in wrong_dec.note
    wrong_enc = m.row_info(age, "encrypt", mode="encrypt")
    assert not wrong_enc.run and wrong_enc.note == "Already encrypted."


def test_row_notes_per_tab():
    assert m.row_info(_f(), "clean").note == ""
    assert m.row_info(_f("x.age", is_age=True), "clean").status == "Not supported"
    assert m.row_info(_f("d", is_dir=True), "clean").note == "Folders can't be cleaned yet."
    assert m.row_info(_f("x.age", is_age=True), "encrypt").note == ""
    assert m.row_info(_f("x.txt"), "encrypt").note == ""
    bad = _f("n.docx", fmt_status="unsupported", fmt="This file type cannot be cleaned yet")
    assert m.row_info(bad, "clean").note == "Not supported yet."
    cc = m.row_info(bad, "clean", frozenset({"encrypt"}))          # Clean page, "Encrypt the cleaned copies" ticked
    assert cc.status == "Can't be cleaned" and cc.can_unclean and not cc.run
    assert not m.row_info(_f("d", is_dir=True), "clean", frozenset({"encrypt"})).run
    assert m.row_info(_f("d", is_dir=True), "encrypt").run
    assert m.row_info(_f("p.jpg", placeholder=True), "clean").status == "Not supported"
    assert m.row_info(_f("x", class_error="PermissionError"), "clean").status == "Not readable"


@pytest.mark.parametrize("tab,acts,label", [
    ("clean", ["clean"] * 2, "Clean metadata"),
    ("clean", [], "Clean metadata"),
    ("encrypt", ["encrypt"] * 2, "Encrypt 2 items"),
    ("encrypt", ["decrypt"], "Decrypt 1 file"),
    ("encrypt", ["encrypt"] * 2 + ["decrypt"], "Encrypt 2 items and decrypt 1"),
    ("encrypt", ["encrypt"] * 12 + ["decrypt"] * 3, "Encrypt and decrypt 15 items"),
])
def test_primary_label(tab, acts, label):
    assert m.primary_label(tab, [m.RowInfo("Ready", "", True, a) for a in acts]) == label


def test_disable_reason_order():
    d = m.disable_reason
    none = frozenset()
    assert d("clean", none, 0, 0, None, running=True) == "Wait for the current run to finish."
    assert d("clean", none, 0, 0, "x") == "Add files to clean."
    assert d("encrypt", none, 0, 0, None) == "Add files or folders."
    assert d("clean", none, 2, 0, "pw") == "Add at least one file that can be cleaned."
    assert d("encrypt", none, 2, 2, "Enter a password.") == "Enter a password."
    assert d("encrypt", none, 2, 2, None) is None
    assert d("encrypt", none, 2, 2, None, pending=True) == "Checking the added items..."


def test_result_rows_from_structured_fields():
    p = Path("C:/x/a.jpg"); out = Path("C:/x/a.cleaned.jpg")
    ok = m.result_row(JobResult(p, True, "whatever", created=out, removed=["Document Info"]), "clean", size_before=3000,
                      size_after=2000)
    assert ok.status == "Done" and "Saved as a.cleaned.jpg. Original kept." in ok.text and "->" in ok.size_text
    kept = m.result_row(JobResult(p, True, "m", created=out, kept=["Thumbnails"]), "clean")
    assert kept.status == "Warning" and "Not removed: Thumbnails" in kept.text
    bad = m.result_row(JobResult(p, False, "m", error_kind="error"), "clean")
    assert bad.status == "Failed" and "Original unchanged" in bad.text
    canc = m.result_row(JobResult(p, False, "m", cancelled=True, error_kind="cancelled"), "clean")
    assert canc.status == "Cancelled"
    enc = m.result_row(JobResult(p, True, "m", created=Path("C:/x/a.jpg.age")), "encrypt")
    assert enc.status == "Done" and enc.text == "Encrypted and verified. Saved as a.jpg.age. Original kept."
    cleaned = m.result_row(JobResult(p, True, "m", created=Path("C:/x/a.jpg.age")), "clean", frozenset({"encrypt"}))
    assert cleaned.status == "Done" and "Cleaned, encrypted and verified" in cleaned.text
    unc = m.result_row(JobResult(p, True, "m", created=Path("C:/x/a.docx.age")), "clean",
                       frozenset({"encrypt"}), uncleanable=True)
    assert unc.status == "Warning" and "without cleaning" in unc.text
    dec = m.result_row(JobResult(Path("C:/x/o.zip.age"), True, "m", created=Path("C:/x/o.zip")), "encrypt")
    assert dec.text.startswith("Decrypted to o.zip")
    for r in (ok, kept, bad, canc, enc):
        assert r.status_cell == r.status and r.status in m.STATUS_KIND   # word only; the icon is drawn


def test_finish_text_cancel_wording():
    assert m.finish_text(["Cancelled", "Cancelled"], 2) == "Cancelled. Nothing was changed."
    t = m.finish_text(["Done", "Done", "Cancelled"], 3)
    assert t.startswith("Originals of cancelled items are unchanged.") and "Nothing was changed" not in t
    assert m.finish_text(["Done", "Failed"], 2) == "" and m.finish_text(["Failed"], 1) == ""    # the banner says it


def test_decrypt_mode_with_nothing_to_decrypt_names_its_state():
    none = [m.RowInfo("Not supported", "Not an .age file.", False)]
    assert m.primary_label("encrypt", [], crypt_mode="decrypt") == "Decrypt"
    assert m.primary_label("encrypt", [], crypt_mode="encrypt") == "Encrypt"
    assert m.disable_reason("encrypt", frozenset(), len(none), 0, None, crypt_mode="decrypt") == "Add .age files."
    assert m.disable_reason("encrypt", frozenset(), 0, 0, None, crypt_mode="decrypt") == "Add files or folders."


def test_summary_level_is_the_worst_severity():
    assert m.summary_level(["Done", "Done"]) == "success"
    assert m.summary_level(["Done", "Warning"]) == "warning"
    assert m.summary_level(["Done", "Skipped"], neutral_skips=True) == "success"      # a file for the other mode
    assert m.summary_level(["Done", "Skipped"]) == "warning"        # listed, but left as it was
    assert m.summary_level(["Done", "Skipped", "Not found"], neutral_skips=True) == "warning"
    assert m.summary_level(["Done", "Failed", "Warning"]) == "error"


def test_first_problem_row_is_selected():
    assert m.first_problem_index(["Done", "Done", "Failed", "Warning"]) == 2
    assert m.first_problem_index(["Done", "Done"]) == 0


def test_the_kept_note_follows_an_encryption_and_nothing_else():
    enc = JobResult(Path("a.txt"), True, "", stages=(("encrypt", "done"), ("verify", "done")))
    assert m.kept_note([None, enc]) == m.KEPT_NOTE and "unencrypted files are still there" in m.KEPT_NOTE
    dec = JobResult(Path("a.age"), True, "")
    clean = JobResult(Path("a.jpg"), True, "", stages=(("clean", "done"),))
    failed = JobResult(Path("a.txt"), False, "", stages=(("encrypt", "done"), ("verify", "failed")))
    assert m.kept_note([dec, clean, failed, None]) == ""
