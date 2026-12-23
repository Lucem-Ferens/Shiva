import ast
import os
from pathlib import Path

import pytest

from shiva import agecli, folder, jobs, ui_model
from shiva.pipeline import encrypt_verify
from shiva.steps import StepOptions, run_steps
from shiva.wipe import shred_file, shred_tree

HAS_AGE = (agecli.bin_dir() / "age.exe").is_file()
needs_age = pytest.mark.skipif(not HAS_AGE, reason="run tools/fetch_third_party.py or set SHIVA_AGE_DIR")


def test_shred_file_removes_file_and_leaves_no_renamed_copy(tmp_path: Path):
    f = tmp_path / "secret.txt"
    f.write_bytes(b"A" * 3_000_000)
    shred_file(f)
    assert list(tmp_path.iterdir()) == []


def test_shred_tree_removes_nested_folder(tmp_path: Path):
    root = tmp_path / "d"
    (root / "a" / "b").mkdir(parents=True)
    (root / "a" / "b" / "x.bin").write_bytes(b"x" * 10)
    (root / "y.bin").write_bytes(b"y")
    rep = shred_tree(root)
    assert not root.exists()
    assert rep.files == 2 and rep.dirs == 3


@pytest.mark.skipif(os.name != "nt", reason="symlink privilege differs")
def test_shred_refuses_symlink(tmp_path: Path):
    target = tmp_path / "t"
    target.write_bytes(b"keep")
    link = tmp_path / "l"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("no symlink privilege")
    with pytest.raises(ValueError):
        shred_file(link)
    assert target.read_bytes() == b"keep"


@needs_age
def test_pipeline_roundtrip_keeps_the_original(tmp_path: Path):
    src = tmp_path / "doc.bin"
    data = os.urandom(200_000)
    src.write_bytes(data)
    dst = encrypt_verify(src, "correct horse")
    assert src.read_bytes() == data and dst.exists()
    out = tmp_path / "back.bin"
    agecli.decrypt_passphrase(dst, out, "correct horse")
    assert out.read_bytes() == data
    assert sorted(p.name for p in tmp_path.iterdir()) == ["back.bin", "doc.bin", "doc.bin.age"]


@needs_age
def test_wrong_passphrase_fails_and_wrong_decrypt_keeps_original(tmp_path: Path):
    src = tmp_path / "doc.bin"
    src.write_bytes(b"data")
    dst = encrypt_verify(src, "pw1")
    assert src.exists()
    with pytest.raises(agecli.AgeError):
        agecli.decrypt_passphrase(dst, tmp_path / "o", "pw2")


@needs_age
def test_existing_output_is_not_overwritten(tmp_path: Path):
    src = tmp_path / "doc.bin"
    src.write_bytes(b"data")
    (tmp_path / "doc.bin.age").write_bytes(b"precious")
    out = encrypt_verify(src, "pw")
    assert out.name == "doc (1).bin.age" and src.exists() and (tmp_path / "doc.bin.age").read_bytes() == b"precious"


def _state(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): None if p.is_dir() else p.read_bytes() for p in root.rglob("*")}


def _png(path: Path) -> Path:
    from PIL import Image
    from PIL.PngImagePlugin import PngInfo
    info = PngInfo(); info.add_text("Comment", "a note that cleaning removes")
    Image.new("RGB", (8, 8), "red").save(path, pnginfo=info)
    return path


@needs_age
@pytest.mark.parametrize("kind", ["file", "folder", "cleaned copy", "clean and encrypt"])
@pytest.mark.parametrize("fails", [False, True])
def test_encrypting_leaves_every_listed_item_as_it_was(tmp_path: Path, monkeypatch, kind, fails):
    """Name and bytes stay on each way to an encrypted file, whether the trial decrypt matches or not."""
    pw = "correct horse battery"
    src = tmp_path / "item"
    if kind == "folder":
        (src / "sub").mkdir(parents=True); (src / "sub" / "a.txt").write_bytes(b"alpha"); (src / "b.txt").write_bytes(b"beta")
    elif kind == "file":
        src.write_bytes(b"payload" * 1000)
    else:
        src = _png(tmp_path / "p.png")
        if kind == "cleaned copy":
            src = run_steps([src], "", StepOptions(clean=True, encrypt=False))[0].created
    before = _state(tmp_path)
    if fails:
        monkeypatch.setattr(agecli, "decrypt_hash_passphrase", lambda *a, **k: "0" * 64)       # files
        monkeypatch.setattr(agecli, "decrypt_consume", lambda *a, **k: "0" * 64)               # folders
    if kind == "clean and encrypt":
        r = run_steps([src], pw, StepOptions(clean=True, encrypt=True))[0]
    else:
        r = jobs.run_jobs([src], pw)[0]
    assert r.ok is not fails
    after = _state(tmp_path)
    if not fails:
        assert after.pop(r.created.name)
    assert after == before


@needs_age
@pytest.mark.skipif(os.name != "nt", reason="Windows sharing rules")
def test_a_file_that_is_open_or_read_only_is_encrypted_and_left_alone(tmp_path: Path):
    f = tmp_path / "a.bin"; f.write_bytes(b"payload"); os.chmod(f, 0o444)
    try:
        with open(f, "rb"):
            out = encrypt_verify(f, "correct horse battery")
        assert out.exists() and f.read_bytes() == b"payload" and not os.access(f, os.W_OK)
    finally:
        os.chmod(f, 0o666)


def test_only_the_modules_that_make_temporary_files_can_overwrite():
    """`wipe` destroys what it is given, so no other module may reach it."""
    src = Path(__file__).resolve().parents[1] / "src"
    users = set()
    for f in src.rglob("*.py"):
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(n, ast.ImportFrom):
                names = {(n.module or "").split(".")[-1]} | {a.name for a in n.names}
            elif isinstance(n, ast.Import):
                names = {a.name.split(".")[-1] for a in n.names}
            else:
                continue
            if "wipe" in names:
                users.add(f.name)
    assert users == {"output.py", "folder.py"}

HEX = "0123456789abcdef0123456789abcdef"
OLD = 1_600_000_000     # idle for years: a leftover of a crashed run, as far as the sweep can tell


@needs_age
@pytest.mark.parametrize("name", [".Docs.shiva-part", ".Docs.shiva-part.claimed-12345678"])
@pytest.mark.parametrize("clean_only", [False, True])
def test_a_listed_file_inside_a_leftover_folder_survives_the_sweep(tmp_path: Path, name, clean_only):
    left = tmp_path / name; (left / "sub").mkdir(parents=True)
    (left / folder.MARKER).write_bytes(b"m")
    f = _png(left / "sub" / "p.png"); before = f.read_bytes()
    os.utime(left, (OLD, OLD))
    opts = StepOptions(clean=clean_only, encrypt=not clean_only, out_dir=tmp_path)
    r = run_steps([f], "correct horse battery", opts)[0]
    assert r.ok and r.created.parent == tmp_path and f.read_bytes() == before


@needs_age
def test_a_leftover_folder_goes_when_no_listed_file_is_inside(tmp_path: Path):
    left = tmp_path / ".Docs.shiva-part"; left.mkdir()
    (left / folder.MARKER).write_bytes(b"m"); (left / "x.txt").write_bytes(b"leftover")
    f = tmp_path / "a.txt"; f.write_bytes(b"alpha")
    assert run_steps([f], "correct horse battery", StepOptions(encrypt=True))[0].ok
    assert not left.exists() and f.read_bytes() == b"alpha"


@needs_age
@pytest.mark.skipif(os.name != "nt", reason="Windows path spelling")
def test_a_listed_file_survives_when_the_output_folder_is_spelled_otherwise(tmp_path: Path):
    f = tmp_path / f".{HEX}.shiva-part"; f.write_bytes(b"alpha"); os.utime(f, (OLD, OLD))
    opts = StepOptions(encrypt=True, out_dir=Path("\\\\?\\" + str(tmp_path)))
    run_steps([f], "correct horse battery", opts)
    assert f.read_bytes() == b"alpha"


@needs_age
def test_a_listed_folder_is_not_changed_by_the_sweep(tmp_path: Path):
    d = tmp_path / "D"; (d / ".x.shiva-part").mkdir(parents=True)
    (d / ".x.shiva-part" / folder.MARKER).write_bytes(b"m"); (d / "a.txt").write_bytes(b"alpha")
    before = _state(d)
    run_steps([d, d / "a.txt"], "correct horse battery", StepOptions(encrypt=True, out_dir=tmp_path))
    assert _state(d) == before


@needs_age
@pytest.mark.parametrize("kind", ["file", "folder"])
def test_a_result_name_that_a_later_run_would_sweep_is_refused(tmp_path: Path, kind):
    src = tmp_path / "in"
    if kind == "file":
        src.write_bytes(b"alpha"); enc = encrypt_verify(src, "correct horse battery")
        bad = tmp_path / f".{HEX}.shiva-part.age"
    else:
        src.mkdir(); (src / "a.txt").write_bytes(b"alpha")
        enc, _ = folder.encrypt_folder_verify(src, "correct horse battery")
        bad = tmp_path / ".q.shiva-part.claimed-0123abcd.tar.age"
    enc.rename(bad)
    before = _state(tmp_path)
    r = jobs.run_jobs([bad], "correct horse battery")[0]
    assert not r.ok and r.error_code == "reserved_name" and _state(tmp_path) == before
    text = ui_model.result_row(r, "encrypt").text
    assert "Rename the .age file" in text


@needs_age
@pytest.mark.skipif(os.name != "nt", reason="NTFS streams")
@pytest.mark.parametrize("kind", ["file", "folder"])
def test_hidden_streams_left_out_of_the_encrypted_file_show_on_the_row(tmp_path: Path, kind):
    src = tmp_path / "item"
    if kind == "file":
        src.write_bytes(b"alpha"); holder = src
    else:
        src.mkdir(); holder = src / "a.txt"; holder.write_bytes(b"alpha")
    with open(f"{holder}:Zone.Identifier", "wb") as fh:
        fh.write(b"[ZoneTransfer]")
    r = jobs.run_jobs([src], "correct horse battery")[0]
    assert r.ok and r.warnings == [] and ui_model.result_row(r, "encrypt").status == "Done"
    with open(f"{holder}:notes", "wb") as fh:
        fh.write(b"hidden")
    r = jobs.run_jobs([src], "correct horse battery")[0]
    row = ui_model.result_row(r, "encrypt")
    assert r.ok and r.warnings == [folder.STREAMS_NOTE] and row.status == "Warning"
    assert any(folder.STREAMS_NOTE in x for x in row.details)


@needs_age
@pytest.mark.skipif(os.name != "nt", reason="NTFS streams")
@pytest.mark.parametrize("kind", ["cleaned", "cannot be cleaned"])
def test_hidden_streams_show_on_the_row_of_clean_and_encrypt_too(tmp_path: Path, kind):
    src = _png(tmp_path / "p.png") if kind == "cleaned" else tmp_path / "x.bin"
    if kind != "cleaned":
        src.write_bytes(b"no known format")
    with open(f"{src}:notes", "wb") as fh:
        fh.write(b"hidden")
    r = run_steps([src], "correct horse battery", StepOptions(clean=True, encrypt=True, allow_unclean=True))[0]
    row = ui_model.result_row(r, "clean", frozenset({"encrypt"}))
    assert r.ok and folder.STREAMS_NOTE in r.warnings and row.status == "Warning"


def _leftover(root: Path) -> Path:
    left = root / ".Docs.shiva-part"; left.mkdir()
    (left / folder.MARKER).write_bytes(b"m")
    return left


def test_an_item_that_is_listed_but_not_part_of_the_run_survives_the_sweep(tmp_path: Path):
    f = _leftover(tmp_path) / "x.bin"; f.write_bytes(b"alpha")
    run = tmp_path / "p.png"; run.write_bytes(b"x")
    assert jobs.sweep_leftovers([run], None, lambda s: None, listed=[f]) == [] and f.read_bytes() == b"alpha"
    jobs.sweep_leftovers([run], None, lambda s: None)
    assert not f.exists()


@pytest.mark.skipif(os.name != "nt", reason="junctions")
@pytest.mark.parametrize("through", [False, True])
def test_a_listed_path_that_is_or_uses_a_junction_in_a_leftover_survives(tmp_path: Path, through):
    import _winapi
    real = tmp_path / "real"; real.mkdir(); (real / "a.txt").write_bytes(b"alpha")
    work = tmp_path / "work"; work.mkdir()
    link = _leftover(work) / "link"; _winapi.CreateJunction(str(real), str(link))
    run = work / "p.png"; run.write_bytes(b"x")
    jobs.sweep_leftovers([run], None, lambda s: None, listed=[link / "a.txt" if through else link])
    assert (link / "a.txt").read_bytes() == b"alpha"


@pytest.mark.parametrize("end", [".", " ", ". ."])
def test_a_reserved_name_is_refused_with_the_ending_windows_drops(end):
    from shiva import output
    with pytest.raises(agecli.AgeError):
        output.check_result_name(f".{HEX}.shiva-part{end}")
    output.check_result_name("notes.txt" + end)


def test_the_listed_items_are_resolved_once_however_many_leftovers_there_are(tmp_path: Path, monkeypatch):
    from shiva import output
    files = [tmp_path / f"f{i}.txt" for i in range(50)]
    for i in range(20):
        p = tmp_path / f".{i:032x}.shiva-part"; p.write_bytes(b"x"); os.utime(p, (OLD, OLD))
    calls = []
    real = output.Listed._load
    monkeypatch.setattr(output.Listed, "_load", lambda self: calls.append(1) or real(self))
    jobs.sweep_leftovers(files, None, lambda s: None)
    assert calls == [1] and not list(tmp_path.glob("*.shiva-part*"))
