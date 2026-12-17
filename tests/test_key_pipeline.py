"""Encrypting to recipient keys and decrypting with a key file, through the real pipelines."""
import pytest

from shiva import agecli, creds, jobs
from shiva.steps import StepOptions, run_steps

pytestmark = pytest.mark.skipif(not (agecli.bin_dir() / "age-keygen.exe").exists(), reason="age binaries absent")


@pytest.fixture(params=[False, True], ids=["standard", "post-quantum"])
def pq(request):
    return request.param


def _keys(pq, with_identity=True):
    ident = agecli.generate_identity(pq)
    return creds.Keys(agecli.identity_recipients(ident), ident if with_identity else None), ident


def test_file_round_trip_with_key_verifies_and_reports_the_recipients(tmp_path, pq):
    k, ident = _keys(pq)
    f = tmp_path / "a.txt"; f.write_bytes(b"secret" * 100)
    r = jobs.run_jobs([f], k, False)[0]
    assert r.ok and r.created.name == "a.txt.age" and f.exists()
    assert r.verified_with_key and r.recipient_count == 1
    assert r.recipient_kinds == ("post-quantum" if pq else "standard") and r.post_quantum_confirmed is pq
    f.unlink()
    d = jobs.run_jobs([r.created], creds.Keys([], ident), False)[0]
    assert d.ok and (tmp_path / "a.txt").read_bytes() == b"secret" * 100


def test_without_a_key_file_nothing_is_verified_and_the_result_says_so(tmp_path):
    k, ident = _keys(False, with_identity=False)
    f = tmp_path / "a.txt"; f.write_bytes(b"x")
    r = jobs.run_jobs([f], k, False)[0]
    assert r.ok and not r.verified_with_key and "not opened to check" in r.message
    assert agecli.decrypt_hash_identity(r.created, ident)       # and it does decrypt


def test_shredding_without_a_key_file_is_refused_and_changes_nothing(tmp_path):
    k, _ = _keys(False, with_identity=False)
    f = tmp_path / "a.txt"; f.write_bytes(b"x")
    r = jobs.run_jobs([f], k, True)[0]
    assert not r.ok and r.error_code == "key_needed_to_verify" and f.read_bytes() == b"x"
    assert [p.name for p in tmp_path.iterdir()] == ["a.txt"]


def test_shredding_with_a_key_file_removes_the_original_after_the_trial_decrypt(tmp_path, pq):
    k, ident = _keys(pq)
    f = tmp_path / "a.txt"; f.write_bytes(b"gone")
    r = jobs.run_jobs([f], k, True)[0]
    assert r.ok and r.verified_with_key and r.original_removed and not f.exists()
    out = tmp_path / "back.txt"
    agecli.decrypt_identity(r.created, out, ident)
    assert out.read_bytes() == b"gone"


def test_folder_round_trip_with_key(tmp_path, pq):
    k, ident = _keys(pq)
    d = tmp_path / "docs"; d.mkdir(); (d / "x.txt").write_bytes(b"1"); (d / "y.txt").write_bytes(b"2")
    r = jobs.run_jobs([d], k, False)[0]
    assert r.ok and r.created.name == "docs.tar.age" and r.verified_with_key
    out = tmp_path / "restored"; out.mkdir()
    dec = jobs.run_jobs([r.created], creds.Keys([], ident), False, out_dir=out)[0]
    assert dec.ok and (out / "docs" / "x.txt").read_bytes() == b"1"


def test_folder_shred_needs_the_key_file(tmp_path):
    k, _ = _keys(False, with_identity=False)
    d = tmp_path / "docs"; d.mkdir(); (d / "x.txt").write_bytes(b"1")
    r = jobs.run_jobs([d], k, True)[0]
    assert not r.ok and r.error_code == "key_needed_to_verify" and (d / "x.txt").read_bytes() == b"1"


def test_mixed_or_empty_or_bad_recipients_are_rejected_before_anything_is_written(tmp_path):
    std, _ = _keys(False)
    pqk, _ = _keys(True)
    f = tmp_path / "a.txt"; f.write_bytes(b"x")
    for k in (creds.Keys(std.recipients + pqk.recipients), creds.Keys([]), creds.Keys(["age1" + "q" * 58])):
        r = jobs.run_jobs([f], k, False)[0]
        assert not r.ok and r.error_code == "recipient_rejected", r.message
    assert [p.name for p in tmp_path.iterdir()] == ["a.txt"]


def test_wrong_key_cannot_decrypt_and_leaves_no_output(tmp_path):
    k, _ = _keys(False)
    f = tmp_path / "a.txt"; f.write_bytes(b"x")
    enc = jobs.run_jobs([f], k, False)[0].created
    f.unlink()
    other = agecli.generate_identity(False)
    r = jobs.run_jobs([enc], creds.Keys([], other), False)[0]
    assert not r.ok and not (tmp_path / "a.txt").exists()
    assert [p.name for p in tmp_path.iterdir()] == ["a.txt.age"]


def test_password_results_carry_no_key_facts(tmp_path):
    f = tmp_path / "a.txt"; f.write_bytes(b"x")
    r = jobs.run_jobs([f], "pw", False)[0]
    assert r.ok and r.recipient_count == 0 and r.recipient_kinds == "" and not r.verified_with_key
    assert r.post_quantum_confirmed is None and "verified" in r.message


def test_steps_pass_keys_through_and_refuse_clean_with_keys(tmp_path):
    k, ident = _keys(False)
    f = tmp_path / "a.txt"; f.write_bytes(b"x")
    r = run_steps([f], k, StepOptions(clean=False, encrypt=True))[0]
    assert r.ok and r.verified_with_key
    r = run_steps([f], k, StepOptions(clean=True, encrypt=True))[0]
    assert not r.ok and r.error_kind == "unsupported"
    enc = tmp_path / "a.txt.age"
    f.unlink()
    r = run_steps([enc], creds.Keys([], ident), StepOptions(encrypt=False))[0]
    assert r.ok and f.read_bytes() == b"x"


@pytest.mark.parametrize("shred", [False, True])
def test_a_key_file_that_is_not_a_recipient_is_refused_before_any_work(tmp_path, shred):
    bob, _ = _keys(False)
    _, mine = _keys(False)
    k = creds.Keys(bob.recipients, mine)
    f = tmp_path / "a.txt"; f.write_bytes(b"x")
    d = tmp_path / "docs"; d.mkdir(); (d / "y.txt").write_bytes(b"y")
    for item in (f, d):
        r = jobs.run_jobs([item], k, shred)[0]
        assert not r.ok and r.error_code == "key_mismatch"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.txt", "docs"] and f.read_bytes() == b"x"


def test_key_file_matching_one_of_several_recipients_is_accepted(tmp_path):
    bob, _ = _keys(False)
    me, mine = _keys(False)
    k = creds.Keys(bob.recipients + me.recipients, mine)
    f = tmp_path / "a.txt"; f.write_bytes(b"x")
    r = jobs.run_jobs([f], k, False)[0]
    assert r.ok and r.verified_with_key and r.recipient_count == 2


def test_cross_mode_decrypt_is_a_clear_failure_without_output(tmp_path):
    k, ident = _keys(False)
    f = tmp_path / "a.txt"; f.write_bytes(b"x")
    d = tmp_path / "docs"; d.mkdir(); (d / "y.txt").write_bytes(b"y")
    pw_files = [jobs.run_jobs([i], "pw", False)[0].created for i in (f, d)]
    key_files = [jobs.run_jobs([i], k, False, out_dir=tmp_path / "k")[0].created for i in ()] or []
    f.unlink()
    for enc in pw_files:                               # password file opened with a key
        r = jobs.run_jobs([enc], creds.Keys([], ident), False)[0]
        assert not r.ok and r.error_code == "key_mismatch"
    kf = jobs.run_jobs([tmp_path / "docs"], k, False)[0].created
    r = jobs.run_jobs([kf], "pw", False)[0]            # key file opened with a password
    assert not r.ok
    assert not (tmp_path / "a.txt").exists() and key_files == []


def test_decrypting_without_a_key_file_has_its_own_code(tmp_path):
    k, _ = _keys(False)
    f = tmp_path / "a.txt"; f.write_bytes(b"x")
    enc = jobs.run_jobs([f], k, False)[0].created
    r = jobs.run_jobs([enc], creds.Keys([], None), False)[0]
    assert not r.ok and r.error_code == "key_needed"


def _photo(tmp_path):
    from PIL import Image
    f = tmp_path / "a.jpg"
    exif = Image.Exif(); exif[0x010F] = "TestCam"
    Image.new("RGB", (16, 16), (1, 2, 3)).save(f, "JPEG", exif=exif.tobytes())
    return f


@pytest.mark.parametrize("with_identity", [True, False])
def test_one_pass_to_keys_writes_only_the_encrypted_file(tmp_path, pq, with_identity):
    k, ident = _keys(pq, with_identity)
    f = _photo(tmp_path); before = f.read_bytes()
    r = run_steps([f], k, StepOptions(clean=True, encrypt=True))[0]
    assert r.ok and r.key_mode and r.verified_with_key is with_identity and r.recipient_count == 1
    assert ("not opened to check" in r.message) is not with_identity
    assert ("verify", "done" if with_identity else "skipped") in r.stages
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.cleaned.jpg.age", "a.jpg"] and f.read_bytes() == before
    out = tmp_path / "back.jpg"; agecli.decrypt_identity(r.created, out, ident)
    assert b"TestCam" not in out.read_bytes()


@pytest.mark.parametrize("unchanged", [False, True])
def test_row_of_a_keys_run_never_claims_an_unchecked_file_was_verified(tmp_path, unchanged):
    from shiva import ui_model
    k, _ = _keys(False, with_identity=False)
    f = _photo(tmp_path)
    if unchanged:        # clean once, then run the clean copy: nothing is left to remove
        f = run_steps([f], "", StepOptions(clean=True, encrypt=False, jpeg_mode="lossless"))[0].created
    r = run_steps([f], k, StepOptions(clean=True, encrypt=True, jpeg_mode="lossless"))[0]
    assert r.ok and r.unchanged is unchanged
    row = ui_model.result_row(r, "clean", frozenset({"encrypt"}))
    assert "and verified" not in row.text and "Encrypted" in row.text
    lines = ui_model.planned_stage_lines(f, StepOptions(clean=True), frozenset({"clean", "encrypt"}), verify=False)
    assert [x.label for x in lines] == ["Clean metadata", "Encrypt"]


@pytest.mark.parametrize("tampered", [False, True])
def test_one_pass_shred_with_a_key_file_needs_the_trial_decrypt_to_match(tmp_path, monkeypatch, tampered):
    k, _ = _keys(False)
    f = _photo(tmp_path); before = f.read_bytes()
    if tampered:
        monkeypatch.setattr(creds.Keys, "verify_file", lambda self, enc, cancel=None: "0" * 64)
    r = run_steps([f], k, StepOptions(clean=True, encrypt=True, shred=True, jpeg_mode="lossless"))[0]
    if tampered:
        assert not r.ok and r.error_code == "verify_failed" and f.read_bytes() == before
        assert [p.name for p in tmp_path.iterdir()] == ["a.jpg"]
    else:
        assert r.ok and r.original_removed and not f.exists()


@pytest.mark.parametrize("case", ["shred without key file", "wrong key file", "no recipients"])
def test_one_pass_refuses_before_writing_anything(tmp_path, case):
    k, _ = _keys(False, with_identity=case != "shred without key file")
    if case == "wrong key file":
        k = creds.Keys(k.recipients, agecli.generate_identity(False))
    if case == "no recipients":
        k = creds.Keys([], None)
    f = _photo(tmp_path); before = f.read_bytes()
    r = run_steps([f], k, StepOptions(clean=True, encrypt=True, shred=case == "shred without key file"))[0]
    assert not r.ok and r.error_code in ("key_needed_to_verify", "key_mismatch", "recipient_rejected")
    assert [p.name for p in tmp_path.iterdir()] == ["a.jpg"] and f.read_bytes() == before


def test_run_jobs_marks_key_runs_and_only_key_runs(tmp_path):
    k, ident = _keys(False)
    f = tmp_path / "a.txt"; f.write_bytes(b"x")
    enc = jobs.run_jobs([f], k, False)[0]
    assert enc.key_mode is True
    f.unlink()
    assert jobs.run_jobs([enc.created], creds.Keys([], ident), False)[0].key_mode is True        # decrypt with a key file
    assert jobs.run_jobs([enc.created], creds.Keys([], None), False)[0].key_mode is True          # a failed key run
    g = tmp_path / "b.txt"; g.write_bytes(b"y")
    assert jobs.run_jobs([g], "pw", False)[0].key_mode is False


def test_too_many_post_quantum_keys_are_refused_up_front(tmp_path):
    keys = [agecli.identity_recipients(agecli.generate_identity(True))[0] for _ in range(16)]
    f = tmp_path / "a.txt"; f.write_bytes(b"x")
    r = jobs.run_jobs([f], creds.Keys(keys), False)[0]
    assert not r.ok and r.error_code == "recipients_too_many", r.message
    assert [p.name for p in tmp_path.iterdir()] == ["a.txt"]
    assert creds.Keys(keys[:14]).check_recipients() is None
