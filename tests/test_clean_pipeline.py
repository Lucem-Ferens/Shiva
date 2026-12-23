import pytest
from PIL import Image

from shiva import agecli, pipeline
from shiva.clean_pipeline import clean_encrypt_verify
from shiva.metadata import Unsupported

HAS_AGE = (agecli.bin_dir() / "age.exe").is_file()
needs_age = pytest.mark.skipif(not HAS_AGE, reason="run tools/fetch_third_party.py or set SHIVA_AGE_DIR")
PW = "correct horse battery staple"


def _jpeg(path, orientation=None):
    img = Image.new("RGB", (32, 32), (10, 120, 200))
    exif = Image.Exif()
    exif[0x010F] = "TestCam"
    if orientation:
        exif[0x0112] = orientation
    img.save(path, "JPEG", exif=exif.tobytes())


@needs_age
def test_clean_encrypt_roundtrip_keeps_the_original(tmp_path):
    src = tmp_path / "a.jpg"
    _jpeg(src)
    res = clean_encrypt_verify(src, PW)
    assert res.output.name == "a.cleaned.jpg.age" and res.cleaned
    assert src.exists()
    back = pipeline.decrypt_file(res.output, PW)
    assert back.name == "a.cleaned.jpg"
    assert b"TestCam" not in back.read_bytes() and b"TestCam" in src.read_bytes()
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".")] == []


@needs_age
def test_a_member_named_like_a_change_line_is_refused(tmp_path):
    import io
    import zipfile
    src = tmp_path / "a.zip"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("note: JPEG re-encoded (lossy)", b"secret text that would be lost")
    src.write_bytes(buf.getvalue())
    with pytest.raises(Exception, match="Windows cannot use"):    # the colon that would spoof a change line is refused
        clean_encrypt_verify(src, PW, {"unknown_members": "omit"})
    assert src.exists()


@needs_age
def test_unsupported_refused_then_allowed_and_said(tmp_path):
    src = tmp_path / "n.txt"
    src.write_text("hello")
    with pytest.raises(Unsupported):
        clean_encrypt_verify(src, PW)
    res = clean_encrypt_verify(src, PW, allow_unclean=True)
    assert not res.cleaned and src.exists() and res.output.name == "n.txt.age"
    assert any("NOT cleaned" in n for n in res.notes)


@needs_age
def test_existing_output_not_overwritten(tmp_path):
    src = tmp_path / "a.jpg"
    _jpeg(src)
    first = clean_encrypt_verify(src, PW)
    first_bytes = first.output.read_bytes()
    second = clean_encrypt_verify(src, PW)
    assert second.output.name == "a.cleaned (1).jpg.age" and first.output.read_bytes() == first_bytes


@needs_age
def test_a_source_that_changes_during_the_run_gives_no_encrypted_file(tmp_path, monkeypatch):
    src = tmp_path / "a.jpg"
    _jpeg(src)
    real = agecli.decrypt_hash_passphrase

    def touch_source(*a, **k):
        got = real(*a, **k)
        with open(src, "ab") as fh:
            fh.write(b"more")
        return got
    monkeypatch.setattr(agecli, "decrypt_hash_passphrase", touch_source)
    with pytest.raises(agecli.AgeError, match="changed while") as e:
        clean_encrypt_verify(src, PW)
    assert e.value.code == "changed_during_run" and [p.name for p in tmp_path.iterdir()] == ["a.jpg"]
