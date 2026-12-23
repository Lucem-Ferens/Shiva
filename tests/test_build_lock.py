"""The dependency lock: every package pinned with hashes, and the build refuses a differing environment."""
from __future__ import annotations

import importlib.util
import re
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load_build():
    spec = importlib.util.spec_from_file_location("shiva_build_tool", ROOT / "tools" / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


build = _load_build()
DEPS = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"]


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def test_every_pin_in_the_lock_carries_hashes():
    text = (ROOT / "requirements" / "lock.txt").read_text(encoding="utf-8")
    blocks = re.split(r"\n(?=[A-Za-z0-9][A-Za-z0-9._-]*==)", text.strip())
    assert len(blocks) >= 10
    for block in blocks:
        assert "--hash=sha256:" in block, block.splitlines()[0]


def test_direct_requirements_are_pinned_in_the_lock_with_the_same_version():
    lock = build.locked_versions()
    wanted = re.findall(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==(\S+)", (ROOT / "requirements" / "lock.in").read_text(encoding="utf-8"), re.M)
    assert wanted
    for name, version in wanted:
        assert lock[_norm(name)] == version


def test_runtime_dependencies_and_what_they_pull_in_are_all_locked():
    lock = build.locked_versions()
    for name in build.dependency_versions(DEPS):
        assert _norm(name) in lock, name


def test_build_stops_when_an_installed_version_differs_from_the_lock(monkeypatch, capsys):
    real = build.md.version
    monkeypatch.setattr(build.md, "version", lambda n: "0.0.0" if _norm(n) == "pillow" else real(n))
    with pytest.raises(SystemExit):
        build.check_environment(DEPS)
    assert "pillow" in capsys.readouterr().err


def test_build_stops_when_a_locked_package_is_not_installed(monkeypatch, capsys):
    real = build.md.version

    def fake(n):
        if _norm(n) == "pikepdf":
            raise build.md.PackageNotFoundError(n)
        return real(n)

    monkeypatch.setattr(build.md, "version", fake)
    with pytest.raises(SystemExit):
        build.check_environment(DEPS)
    assert "pikepdf" in capsys.readouterr().err


class _FakeDist:
    def __init__(self, name, version):
        self.metadata = {"Name": name}
        self.version = version


def test_build_stops_when_an_extra_package_is_installed(monkeypatch, capsys):
    real = build.md.distributions
    monkeypatch.setattr(build.md, "distributions", lambda: [*real(), _FakeDist("numpy", "9.9")])
    with pytest.raises(SystemExit):
        build.check_environment(DEPS)
    assert "numpy is installed but is not in the lock" in capsys.readouterr().err


def test_build_stops_when_a_locked_package_is_installed_twice(monkeypatch, capsys):
    real = build.md.distributions
    monkeypatch.setattr(build.md, "distributions", lambda: [*real(), _FakeDist("Pillow", "0.0.1")])
    with pytest.raises(SystemExit):
        build.check_environment(DEPS)
    assert "pillow is installed more than once" in capsys.readouterr().err


def test_build_info_names_the_compiler_and_runner_without_paths(tmp_path):
    report = tmp_path / "shiva_launcher.build" / "scons-report.txt"
    report.parent.mkdir()
    cl = r"C:\Tools Files\VC\Tools\MSVC\14.44.35207\bin\Hostx64\x64\cl.exe"
    report.write_text(f"msvc_mode=True\nthe_cc_name=cl.exe\nthe_compiler={cl}\n", encoding="utf-8")
    lines = build.toolchain_lines(tmp_path, {"ImageOS": "win25", "ImageVersion": "20261201.1"})
    assert lines == ["compiler: cl.exe (MSVC 14.44.35207)", "runner image: win25 20261201.1"]


def test_build_info_takes_the_msvc_version_key_when_the_compiler_has_no_path(tmp_path):
    report = tmp_path / "shiva_launcher.build" / "scons-report.txt"
    report.parent.mkdir()
    report.write_text("MSVC_VERSION=14.5\nthe_cc_name=cl\nthe_compiler=cl\n", encoding="utf-8")
    assert build.toolchain_lines(tmp_path, {}) == ["compiler: cl (MSVC 14.5)"]


def test_build_info_says_unknown_without_a_compiler_report(tmp_path):
    assert build.toolchain_lines(tmp_path, {}) == ["compiler: unknown"]


def test_the_self_test_runs_outside_the_repository_with_the_system_drive(monkeypatch, tmp_path):
    seen, said = {}, ["ISOLATION_ON\nSELFTEST_OK\n"]

    def fake_run(cmd, **kwargs):
        seen.update(kwargs)
        return build.subprocess.CompletedProcess(cmd, 0, said[0], "")

    monkeypatch.setattr(build.subprocess, "run", fake_run)
    build.selftest(tmp_path)
    assert seen["env"]["SystemDrive"]
    assert seen["cwd"] == seen["env"]["TEMP"]
    assert not Path(seen["cwd"]).exists()          # the scratch folder is removed afterwards
    said[0] = "ISOLATION_OFF\nSELFTEST_OK\n"        # a build whose file reader cannot be isolated is not shipped
    with pytest.raises(SystemExit):
        build.selftest(tmp_path)


def test_the_libraries_of_a_wheel_go_beside_the_program(tmp_path):
    (tmp_path / "some.libs").mkdir()
    (tmp_path / "some.libs" / "a-1.dll").write_bytes(b"a")
    build.move_wheel_libs(tmp_path)
    assert [p.name for p in tmp_path.rglob("*")] == ["a-1.dll"]


def test_the_build_stops_when_a_library_has_the_name_of_another(tmp_path):
    (tmp_path / "some.libs").mkdir()
    (tmp_path / "some.libs" / "a.dll").write_bytes(b"a")
    (tmp_path / "a.dll").write_bytes(b"other")
    with pytest.raises(SystemExit):
        build.move_wheel_libs(tmp_path)
    assert (tmp_path / "a.dll").read_bytes() == b"other"
