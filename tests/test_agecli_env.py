"""What the age processes get from the environment, and that they leave nothing in the working folder."""
from __future__ import annotations

import os

import pytest

from shiva import agecli

ALLOWED = {"PATH", "SystemRoot", "AGE_PASSPHRASE"}
binaries = pytest.mark.skipif(not (agecli.bin_dir() / "age.exe").exists(), reason="age binaries absent")


class _Stop(Exception):
    pass


@pytest.fixture
def seen(monkeypatch, tmp_path):
    """The environment handed to each age process; nothing is started."""
    folder = tmp_path / "age"
    folder.mkdir()
    for name in ("age.exe", "age-keygen.exe"):
        (folder / name).write_bytes(b"")
    monkeypatch.setenv("SHIVA_AGE_DIR", str(folder))
    monkeypatch.setenv("AGE_PASSPHRASE", "left over in the parent")
    monkeypatch.setenv("AGEDEBUG", "plugin")
    monkeypatch.setenv("GODEBUG", "http2debug=2")
    envs = []

    def fake_popen(cmd, **kwargs):
        envs.append(kwargs["env"])
        raise _Stop

    monkeypatch.setattr(agecli.subprocess, "Popen", fake_popen)
    return folder, envs


def _check(folder, env, passphrase):
    assert set(env) <= ALLOWED
    assert env["PATH"] == str(folder)
    assert env.get("AGE_PASSPHRASE") == passphrase
    if "SystemRoot" in os.environ:
        assert env["SystemRoot"] == os.environ["SystemRoot"]


@pytest.mark.parametrize("passphrase", ["a password", None])
def test_the_streaming_call_passes_only_what_age_needs(seen, tmp_path, passphrase):
    folder, envs = seen
    with pytest.raises(_Stop):
        agecli._run(["-e"], None, tmp_path / "out.age", passphrase, feeder=lambda w: None)
    _check(folder, envs[0], passphrase)


@pytest.mark.parametrize("passphrase", ["a password", None])
def test_the_key_tool_call_passes_only_what_age_needs(seen, passphrase):
    folder, envs = seen
    with pytest.raises(_Stop):
        agecli._tool("age-keygen.exe", ["-y"], passphrase=passphrase)
    _check(folder, envs[0], passphrase)


@binaries
def test_real_age_runs_leave_the_working_folder_empty(monkeypatch, tmp_path):
    work, data = tmp_path / "work", tmp_path / "data"
    work.mkdir()
    data.mkdir()
    monkeypatch.chdir(work)
    plain = data / "p.txt"
    plain.write_bytes(b"plain text")
    agecli.encrypt_passphrase(plain, data / "pw.age", "a password")
    agecli.decrypt_passphrase(data / "pw.age", data / "pw.txt", "a password")
    for post_quantum in (False, True):
        identity = agecli.generate_identity(post_quantum)
        out = data / f"key{int(post_quantum)}.age"
        agecli.encrypt_recipients(plain, out, agecli.identity_recipients(identity))
        agecli.decrypt_identity(out, data / f"key{int(post_quantum)}.txt", identity)
        agecli.unlock_identity(agecli.protect_identity(identity, "a password"), "a password")
        agecli.inspect(out)
    assert (data / "pw.txt").read_bytes() == b"plain text"
    assert list(work.iterdir()) == []


@binaries
def test_real_age_finds_its_plugin_when_the_folder_name_has_a_semicolon(monkeypatch, tmp_path):
    folder = tmp_path / "age;bin"
    folder.mkdir()
    for f in agecli.bin_dir().iterdir():
        if f.is_file():
            (folder / f.name).write_bytes(f.read_bytes())
    monkeypatch.setenv("SHIVA_AGE_DIR", str(folder))
    plain = tmp_path / "p.txt"
    plain.write_bytes(b"plain text")
    agecli.encrypt_passphrase(plain, tmp_path / "pw.age", "a password")
    agecli.decrypt_passphrase(tmp_path / "pw.age", tmp_path / "pw.txt", "a password")
    assert (tmp_path / "pw.txt").read_bytes() == b"plain text"


@binaries
def test_missing_input_leaves_no_output_file(tmp_path):
    dst = tmp_path / "out.age"
    with pytest.raises(OSError):
        agecli.encrypt_passphrase(tmp_path / "absent.bin", dst, "pw")
    assert not dst.exists()        # the output created first must not be left behind
    dst.write_bytes(b"")           # and its handle is closed, so the name is free again
    dst.unlink()
