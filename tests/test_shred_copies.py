"""Shredding a cleaned copy during encryption: only the content that cleaning saved is destroyed."""
import os

import pytest
from PIL import Image

from shiva import agecli, stages, ui_model
from shiva.steps import StepOptions, run_steps

pytestmark = pytest.mark.skipif(not (agecli.bin_dir() / "age.exe").is_file(), reason="age binaries absent")
PW = "correct horse battery"


def _copy(tmp_path):
    src = tmp_path / "a.jpg"
    exif = Image.Exif(); exif[0x010F] = "TestCam"
    Image.new("RGB", (16, 16), (1, 2, 3)).save(src, "JPEG", exif=exif.tobytes())
    r = run_steps([src], "", StepOptions(clean=True, encrypt=False))[0]
    assert r.ok and r.created_sha256
    return src, r.created, r.created_sha256


def _encrypt(copy, digest, extra=()):
    return run_steps([copy, *extra], PW, StepOptions(encrypt=True, copies={str(copy): digest}, shred_copies=True))


def _new_times(p):
    os.utime(p, (1, 1))


def _same_bytes_new_file(p):
    data = p.read_bytes(); p.unlink(); p.write_bytes(data)


@pytest.mark.parametrize("change", [lambda p: None, _new_times, _same_bytes_new_file])
def test_copy_with_the_saved_content_is_shredded(tmp_path, change):
    src, copy, digest = _copy(tmp_path)
    change(copy)
    r = _encrypt(copy, digest)[0]
    assert r.ok and r.original_removed and not copy.exists() and r.created.exists() and src.exists()
    assert ("shred", "attempted") in r.stages


def _append(p):
    with open(p, "ab") as f:
        f.write(b"x")


def _replace(p):
    Image.new("RGB", (8, 8), (9, 9, 9)).save(p, "JPEG")


@pytest.mark.parametrize("change", [_append, _replace])
def test_changed_copy_is_encrypted_but_kept(tmp_path, change):
    _src, copy, digest = _copy(tmp_path)
    change(copy)
    now = copy.read_bytes()
    r = _encrypt(copy, digest)[0]
    assert r.ok and r.created.exists() and copy.read_bytes() == now
    assert r.original_untouched and not r.original_removed and "content differs" in r.message


def test_other_listed_files_are_not_shredded(tmp_path):
    _src, copy, digest = _copy(tmp_path)
    other = tmp_path / "other.bin"; other.write_bytes(b"keep me")
    res = _encrypt(copy, digest, [other])
    assert not copy.exists() and other.read_bytes() == b"keep me" and not res[1].shred_attempted


def test_folder_at_the_copy_path_is_left_alone(tmp_path):
    _src, copy, digest = _copy(tmp_path)
    copy.unlink(); copy.mkdir(); (copy / "f").write_bytes(b"y")
    r = _encrypt(copy, digest)[0]
    assert not r.ok and (copy / "f").read_bytes() == b"y" and r.created is None


def _row(r):
    return ui_model.result_row(r, "encrypt", frozenset())      # the page's check box is not ticked


def test_row_says_the_copy_was_shredded_or_kept(tmp_path):
    _src, copy, digest = _copy(tmp_path)
    gone = _row(_encrypt(copy, digest)[0])
    assert gone.status == "Done" and "Original shredded" in gone.text and "Original kept" not in gone.text
    _src, copy, digest = _copy(tmp_path)
    _append(copy)
    kept = _row(_encrypt(copy, digest)[0])
    assert kept.status == "Warning" and "changed after cleaning" in kept.text


def test_changed_copy_is_kept_with_both_choices(tmp_path):
    _src, copy, digest = _copy(tmp_path)
    _append(copy)
    r = run_steps([copy], PW, StepOptions(encrypt=True, shred=True, copies={str(copy): digest}, shred_copies=True))[0]
    assert copy.exists() and r.original_untouched and ("shred", "skipped") in r.stages


@pytest.mark.parametrize("edited", [False, True])
@pytest.mark.parametrize("originals,copies", [(False, False), (True, False), (False, True), (True, True)])
def test_each_choice_covers_only_its_own_items(tmp_path, originals, copies, edited):
    _src, copy, digest = _copy(tmp_path)
    if edited:
        _append(copy)
    other = tmp_path / "other.bin"; other.write_bytes(b"an original")
    opts = StepOptions(encrypt=True, shred=originals, copies={str(copy): digest}, shred_copies=copies)
    planned = [("shred" in stages.planned(p, opts)) for p in (copy, other)]
    res = run_steps([copy, other], PW, opts)
    assert all(r.ok and r.created.exists() for r in res)
    assert planned == [copies, originals]
    assert copy.exists() == (edited or not copies) and other.exists() != originals
    assert res[0].original_removed == (copies and not edited) and res[0].original_untouched == (copies and edited)
