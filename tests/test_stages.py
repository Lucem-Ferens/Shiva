"""Stage recording: what each run passes through, and proof that recording changes nothing."""
import ast
import hashlib
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from PIL import Image

from shiva import agecli, clean_pipeline, output, stages
from shiva.metadata import CleanCancelled
from shiva.stages import CLEAN, ENCRYPT, VERIFY, planned
from shiva.steps import StepOptions, run_steps

SRC = Path(__file__).resolve().parents[1] / "src" / "shiva"
PW = "correct horse battery staple x"
needs_age = pytest.mark.skipif(not (agecli.bin_dir() / "age.exe").is_file(), reason="age binaries absent")


def _jpeg(path):
    img = Image.new("RGB", (16, 16), (1, 2, 3))
    exif = Image.Exif(); exif[0x010F] = "TestCam"
    img.save(path, "JPEG", exif=exif.tobytes())


def _plain(d, name="plain.bin"):
    f = d / name; f.write_bytes(b"P" * 3000)
    return f


def _fold(d):
    fo = d / "fold"; fo.mkdir()
    (fo / "a.txt").write_bytes(b"A" * 2000); (fo / "b.txt").write_bytes(b"B" * 2000)
    return fo


def _run(p, **kw):
    cancel = kw.pop("cancel", None)
    r = run_steps([p], PW, StepOptions(**kw), cancel=cancel)[0]
    assert [n for n, _ in r.stages] == list(planned(p, StepOptions(**kw))), r.stages
    return r


def _st(r):
    return dict(r.stages)


# ---------------------------------------------------------------- success paths

@needs_age
def test_success_paths_record_planned_stages(tmp_path):
    f = _plain(tmp_path)
    assert _run(f, encrypt=True).stages == ((ENCRYPT, "done"), (VERIFY, "done"))
    assert f.exists()
    j = tmp_path / "a.jpg"; _jpeg(j)
    assert _run(j, clean=True, encrypt=True).stages == (
        (CLEAN, "done"), (ENCRYPT, "done"), (VERIFY, "done"))
    fo = _fold(tmp_path)
    assert _run(fo, encrypt=True).stages == ((ENCRYPT, "done"), (VERIFY, "done"))


@needs_age
def test_age_decrypt_records_nothing(tmp_path):
    f = _plain(tmp_path)
    run_steps([f], PW, StepOptions(encrypt=True))
    f.unlink()
    r = run_steps([tmp_path / "plain.bin.age"], PW, StepOptions())[0]
    assert r.ok and r.stages == () and planned(tmp_path / "x.age", StepOptions()) == ()


def test_clean_only_has_no_verify(tmp_path):
    j = tmp_path / "a.jpg"; _jpeg(j)
    assert _run(j, clean=True, encrypt=False).stages == ((CLEAN, "done"),)


# ---------------------------------------------------------------- early exits keep planned names

def test_early_returns_and_cancel_before_start_list_every_planned_stage_not_started(tmp_path):
    f = _plain(tmp_path)
    ev = threading.Event(); ev.set()
    r = _run(f, encrypt=True, cancel=ev)
    assert r.cancelled and set(_st(r).values()) == {"not_started"}
    t = tmp_path / "n.txt"; t.write_text("x")
    r = _run(t, clean=True, encrypt=False)                            # unsupported format
    assert not r.ok and _st(r) == {CLEAN: "not_started"}
    d = tmp_path / "d"; d.mkdir()
    r = _run(d, clean=True, encrypt=False)                            # folders cannot be cleaned
    assert not r.ok and _st(r) == {CLEAN: "not_started"}
    r = _run(f, clean=False, encrypt=False)
    assert r.stages == ()
    a = tmp_path / "z.age"; a.write_bytes(b"x")
    r = _run(a, decrypt_age=False, encrypt=True)
    assert not r.ok and r.stages == ()


# ---------------------------------------------------------------- failures, cancel and changed files

@needs_age
def test_trial_decrypt_mismatch(tmp_path, monkeypatch):
    f = _plain(tmp_path); before = f.read_bytes()
    monkeypatch.setattr(agecli, "decrypt_hash_passphrase", lambda *a, **k: "0" * 64)
    r = _run(f, encrypt=True)
    assert not r.ok and r.error_code == "verify_failed"
    assert _st(r) == {ENCRYPT: "done", VERIFY: "failed"}
    assert f.read_bytes() == before and [p.name for p in tmp_path.iterdir()] == ["plain.bin"]


@needs_age
def test_internal_hash_mismatch_fails_encrypt(tmp_path, monkeypatch):
    j = tmp_path / "a.jpg"; _jpeg(j)
    monkeypatch.setattr(agecli, "encrypt_stream", lambda *a, **k: "0" * 64)
    r = _run(j, clean=True, encrypt=True)
    assert not r.ok and _st(r) == {CLEAN: "done", ENCRYPT: "failed", VERIFY: "not_started"}


@needs_age
def test_cancel_during_each_stage(tmp_path, monkeypatch):
    j = tmp_path / "a.jpg"; _jpeg(j); before = j.read_bytes()
    ev = threading.Event()

    def clean_cancel(*a, **k):
        raise CleanCancelled("Cancelled")
    with monkeypatch.context() as m:
        m.setattr(clean_pipeline.runner, "clean_bytes", clean_cancel)
        r = _run(j, clean=True, encrypt=True, cancel=ev)
    assert r.cancelled and _st(r) == {CLEAN: "cancelled", ENCRYPT: "not_started", VERIFY: "not_started"}

    def stop(*a, **k):
        raise agecli.Cancelled("Cancelled")
    with monkeypatch.context() as m:
        m.setattr(agecli, "encrypt_stream", stop)
        r = _run(j, clean=True, encrypt=True, cancel=ev)
    assert r.cancelled and _st(r) == {CLEAN: "done", ENCRYPT: "cancelled", VERIFY: "not_started"}
    with monkeypatch.context() as m:
        m.setattr(agecli, "decrypt_hash_passphrase", stop)
        r = _run(j, clean=True, encrypt=True, cancel=ev)
    assert r.cancelled and _st(r) == {CLEAN: "done", ENCRYPT: "done", VERIFY: "cancelled"}
    f = _plain(tmp_path)
    with monkeypatch.context() as m:
        m.setattr(agecli, "decrypt_hash_passphrase", stop)
        r = _run(f, encrypt=True, cancel=ev)
    assert _st(r) == {ENCRYPT: "done", VERIFY: "cancelled"}
    assert j.read_bytes() == before and f.exists() and sorted(p.name for p in tmp_path.iterdir()) == ["a.jpg", "plain.bin"]


@needs_age
def test_changed_during_run_and_after_verify(tmp_path, monkeypatch):
    f = _plain(tmp_path)
    real = agecli.decrypt_hash_passphrase

    def touch_source(*a, **k):
        h = real(*a, **k)
        with open(f, "ab") as fh:
            fh.write(b"more")
        return h
    with monkeypatch.context() as m:
        m.setattr(agecli, "decrypt_hash_passphrase", touch_source)
        r = _run(f, encrypt=True)
    assert r.error_code == "changed_during_run" and _st(r) == {ENCRYPT: "done", VERIFY: "failed"}

    g = _plain(tmp_path, "g.bin")
    real_publish = output.publish_numbered

    def grow(*a):
        final, renamed = real_publish(*a)
        with open(final, "ab") as fh:
            fh.write(b"x")
        return final, renamed
    with monkeypatch.context() as m:
        m.setattr(output, "publish_numbered", grow)
        r = _run(g, encrypt=True)
    assert r.error_code == "changed_after_verify" and g.exists()
    assert _st(r) == {ENCRYPT: "done", VERIFY: "failed"}

    # the same size re-check on the Clean + Encrypt path and on the folder path
    j = tmp_path / "a.jpg"; _jpeg(j)
    with monkeypatch.context() as m:
        m.setattr(output, "publish_numbered", grow)
        r = _run(j, clean=True, encrypt=True)
    assert r.error_code == "changed_after_verify" and j.exists()
    assert _st(r) == {CLEAN: "done", ENCRYPT: "done", VERIFY: "failed"}

    fo = _fold(tmp_path)
    with monkeypatch.context() as m:
        m.setattr(output, "publish_numbered", grow)
        r = _run(fo, encrypt=True)
    assert r.error_code == "changed_after_verify" and (fo / "a.txt").exists()
    assert _st(r) == {ENCRYPT: "done", VERIFY: "failed"}


# ---------------------------------------------------------------- skipped stages

@needs_age
def test_unclean_encrypt_skips_clean(tmp_path):
    t = _plain(tmp_path, "n.txt")
    r = _run(t, clean=True, encrypt=True, allow_unclean=True)
    assert r.ok and t.exists()
    assert _st(r) == {CLEAN: "skipped", ENCRYPT: "done", VERIFY: "done"}


# ---------------------------------------------------------------- a raising recorder changes nothing

class _Boom:
    def append(self, *_):
        raise RuntimeError("recorder store down")

    def __iter__(self):
        raise RuntimeError("recorder store down")


def _enc(d, **kw):
    return run_steps([_plain(d)], PW, StepOptions(**kw))


def _enc_jpeg(d, **kw):
    j = d / "a.jpg"; _jpeg(j)
    return run_steps([j], PW, StepOptions(**kw))


def _enc_folder(d, **kw):
    return run_steps([_fold(d)], PW, StepOptions(**kw))


def _clean_only(d):
    j = d / "a.jpg"; _jpeg(j)
    return run_steps([j], PW, StepOptions(clean=True, encrypt=False))


def _decrypt(d):
    run_steps([_plain(d)], PW, StepOptions(encrypt=True))
    (d / "plain.bin").unlink()
    return run_steps([d / "plain.bin.age"], PW, StepOptions())


def _verify_failed(d, mp):
    mp.setattr(agecli, "decrypt_hash_passphrase", lambda *a, **k: "0" * 64)
    return _enc(d, encrypt=True)


def _cancel(d, mp):
    def stop(*a, **k):
        raise agecli.Cancelled("Cancelled")
    mp.setattr(agecli, "decrypt_hash_passphrase", stop)
    return run_steps([_plain(d)], PW, StepOptions(encrypt=True), cancel=threading.Event())


SCENARIOS = {
    "encrypt": lambda d, mp: _enc(d, encrypt=True),
    "clean+encrypt": lambda d, mp: _enc_jpeg(d, clean=True, encrypt=True),
    "folder": lambda d, mp: _enc_folder(d, encrypt=True),
    "clean only": lambda d, mp: _clean_only(d),
    "decrypt": lambda d, mp: _decrypt(d),
    "verify failed": _verify_failed,
    "cancel": _cancel,
}


def _snapshot(d, results):
    fields = []
    for r in results:
        row = {k: v for k, v in vars(r).items() if k != "stages"}
        fields.append({k: (str(v).replace(str(d), "<d>") if v is not None and not isinstance(v, (bool, list)) else
                           ([str(x).replace(str(d), "<d>") for x in v] if isinstance(v, list) else v))
                       for k, v in row.items()})
    disk = {}
    for p in sorted(d.rglob("*")):
        rel = p.relative_to(d).as_posix()
        disk[rel] = None if p.is_dir() or p.suffix == ".age" else hashlib.sha256(p.read_bytes()).hexdigest()
    return fields, disk


@needs_age
@pytest.mark.parametrize("name", list(SCENARIOS))
def test_raising_recorder_changes_nothing(tmp_path, name):
    out = {}
    for label in ("working", "raising"):
        d = tmp_path / label; d.mkdir()
        with pytest.MonkeyPatch.context() as mp:
            if label == "raising":
                mp.setattr(stages.Recorder, "_new_store", staticmethod(lambda: _Boom()))
            res = SCENARIOS[name](d, mp)
        out[label] = (res, _snapshot(d, res))
    assert out["working"][1] == out["raising"][1]
    assert all(r.stages == () for r in out["raising"][0])
    if name not in ("decrypt",):
        assert any(r.stages for r in out["working"][0])


# ---------------------------------------------------------------- static guard: recorder calls stay out of the code that overwrites

def _tree(name):
    return ast.parse((SRC / name).read_text(encoding="utf-8"))


def _names(node):
    out = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Name):
            out.add(n.id)
        elif isinstance(n, ast.Attribute):
            out.add(n.attr)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            out.update(a.name.split(".")[-1] for a in n.names)
            if isinstance(n, ast.ImportFrom) and n.module:
                out.add(n.module.split(".")[-1])
    return out


RECORDER_NAMES = {"rec", "stages", "NULL", "Recorder", "begin"}


def test_recorder_names_absent_from_the_code_that_overwrites():
    for f in ("wipe.py", "heldfile.py"):
        assert not _names(_tree(f)) & RECORDER_NAMES, f


# ---------------------------------------------------------------- shape and imports

def test_stages_is_an_immutable_tuple_and_the_module_is_standalone():
    from shiva.jobs import JobResult
    assert JobResult(Path("x"), True, "m").stages == ()
    rec = stages.Recorder((ENCRYPT,))
    rec.begin(ENCRYPT)
    frozen = rec.freeze(JobResult(Path("x"), False, "m"))
    assert isinstance(frozen, tuple) and all(isinstance(s, tuple) for s in frozen)
    imported = set()
    for n in ast.walk(_tree("stages.py")):
        if isinstance(n, ast.Import):
            imported.update(a.name.split(".")[0] for a in n.names)
        elif isinstance(n, ast.ImportFrom):
            assert n.level == 0, "no import from inside shiva"
            imported.add((n.module or "").split(".")[0])
    assert imported <= {"__future__", "pathlib"}
    code = "import sys; import shiva.stages; assert not [m for m in sys.modules if m.startswith('PySide6')]"
    env = dict(os.environ, PYTHONPATH=str(SRC.parent))
    assert subprocess.run([sys.executable, "-c", code], env=env).returncode == 0


def test_recorder_never_raises():
    rec = stages.Recorder((CLEAN, VERIFY))
    rec._events = _Boom()
    rec.begin(CLEAN); rec.done(CLEAN); rec.skip(VERIFY)
    assert rec.freeze(object()) == ()
    assert stages.NULL.freeze(object()) == ()
