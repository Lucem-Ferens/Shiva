"""The isolated file reader: what it cannot do (with the same attempt outside as a control), and that nothing stays behind.

Everything runs on a small copy of the Python runtime in the temporary folder. The installed Python and the repository are
never opened to the container."""
import ctypes
import io
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from ctypes import wintypes as w
from pathlib import Path

import pytest

if os.name != "nt":
    pytest.skip("Windows containers", allow_module_level=True)

from shiva import container, errors, sandbox  # noqa: E402
from shiva.metadata import CleanError, runner  # noqa: E402

MEMORY = 1 << 30
SECRET = "settings beside the program"


def acls(folder):
    out = {}
    for p in [folder, *folder.rglob("*")]:
        h = container._open(str(p), container._READ_CONTROL)
        try:
            out[p.relative_to(folder).as_posix()] = container._entries(h)
        finally:
            sandbox._k32.CloseHandle(h)
    return out


@pytest.fixture(scope="module")
def runtime(tmp_path_factory):
    """python.exe with its library in one file, Pillow and this package."""
    base, dst = Path(sys.base_prefix), tmp_path_factory.mktemp("rt")
    v = f"python{sys.version_info[0]}{sys.version_info[1]}"
    for name in ("python.exe", f"{v}.dll", "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
        shutil.copy(base / name, dst / name)
    shutil.copytree(base / "DLLs", dst / "DLLs", ignore=shutil.ignore_patterns("*test*", "tcl*", "tk*", "*.ico", "*.cat"))
    with zipfile.ZipFile(dst / f"{v}.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for f in (base / "Lib").rglob("*.py"):
            rel = f.relative_to(base / "Lib").as_posix()
            if rel.split("/")[0] not in ("site-packages", "test", "idlelib", "tkinter", "turtledemo", "ensurepip", "lib2to3"):
                z.write(f, rel)
    import PIL
    skip = shutil.ignore_patterns("__pycache__")
    shutil.copytree(Path(PIL.__file__).parent, dst / "app" / "PIL", ignore=skip)
    shutil.copytree(Path(container.__file__).parent, dst / "app" / "shiva", ignore=shutil.ignore_patterns("__pycache__", "gui", "translations"))
    (dst / f"{v}._pth").write_text(f"{v}.zip\nDLLs\n.\napp\n", encoding="utf-8")
    names = sorted(p.relative_to(dst).as_posix() for p in dst.rglob("*") if p.is_file())
    (dst / container.LIST).write_text("\n".join(names) + "\n", encoding="utf-8")
    (dst / "secret.txt").write_text(SECRET, encoding="utf-8")
    # Python lists its folders to find modules, the built program does not: here, and only here, folders may be listed
    sid = container._derive()
    for d in [dst, *(p for p in dst.rglob("*") if p.is_dir())]:
        subprocess.run(["icacls", str(d), "/grant", f"*{sandbox.sid_text(sid)}:(RX)"], check=True, capture_output=True)
    sandbox._adv.FreeSid(sid)
    return dst


def opened(box):
    """The files with an entry for the container."""
    return {name for name, text in acls(box.folder).items() if box.sid in text and (box.folder / name).is_file()}


@pytest.fixture
def iso(runtime):
    before = acls(runtime)
    box = container.Isolation(runtime)
    yield box
    box.shutdown()
    assert acls(runtime) == before                     # every test leaves every access list as it was
    assert not profile_exists()


def profile_exists():
    import winreg
    key = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppContainer\Mappings"
    sid = container._derive()
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CURRENT_USER, key + chr(92) + sandbox.sid_text(sid)))
        return True
    except FileNotFoundError:
        return False
    finally:
        sandbox._adv.FreeSid(sid)


def run(start, code):
    p = start(code)
    try:
        p.stdin.close()
        return p.stdout.read().decode().split()
    finally:
        p.close()


def inside(box, code):
    return run(lambda c: box.start([str(box.folder / "python.exe"), "-c", c], {}, MEMORY), code)


def outside(box, code):
    return run(lambda c: sandbox.start([str(box.folder / "python.exe"), "-c", c], {}, MEMORY), code)


# ---------------------------------------------------------------- what it cannot do
def test_no_other_files_and_no_network(iso, tmp_path):
    canary = tmp_path / "canary.txt"
    canary.write_text("x", encoding="utf-8")
    server = socket.socket(); server.bind(("127.0.0.1", 0)); server.listen(5)
    code = f"""
import socket
def t(f):
    try: f(); print('yes')
    except OSError: print('no')
t(lambda: open({str(canary)!r}).read())
t(lambda: open({str(iso.folder / 'secret.txt')!r}).read())
t(lambda: open({str(iso.folder / container.LIST)!r}).read())
t(lambda: open({str(iso.folder / 'app' / 'new.txt')!r}, 'w').close())
t(lambda: open({str(iso.folder / 'app' / 'PIL' / '__init__.py')!r}, 'r+b').close())
t(lambda: socket.create_connection(('127.0.0.1', {server.getsockname()[1]}), 5).close())"""
    try:
        assert outside(iso, code) == ["yes"] * 6
        (iso.folder / "app" / "new.txt").unlink()
        assert inside(iso, code) == ["no"] * 6
    finally:
        server.close()


def threads_of(pid):
    """Asked from outside: a contained process gets no list of the others."""
    class T(ctypes.Structure):
        _fields_ = [(n, w.DWORD) for n in ("size", "usage", "tid", "pid", "pri", "delta", "flags")]
    k = ctypes.WinDLL("kernel32")
    k.CreateToolhelp32Snapshot.restype = w.HANDLE
    k.Thread32First.argtypes = k.Thread32Next.argtypes = [w.HANDLE, ctypes.POINTER(T)]
    s, e, out = w.HANDLE(k.CreateToolhelp32Snapshot(4, 0)), T(size=ctypes.sizeof(T)), []
    more = k.Thread32First(s, ctypes.byref(e))
    while more:
        if e.pid == pid:
            out.append(e.tid)
        more = k.Thread32Next(s, ctypes.byref(e))
    k.CloseHandle(s)
    return out


REACH = """
import ctypes
from ctypes import wintypes as w
k = ctypes.WinDLL('kernel32')
k.OpenProcess.restype = k.OpenThread.restype = w.HANDLE
print('process' if k.OpenProcess(0x1000, False, PID) else 'no', sum(bool(k.OpenThread(0x0800, False, t)) for t in TIDS))"""


@pytest.mark.parametrize("guarded", [True, False])
def test_one_helper_cannot_open_another_or_its_threads(iso, monkeypatch, guarded):
    if not guarded:                                    # the control: threads started later are open to the next helper
        monkeypatch.setattr(sandbox, "_only_the_user", lambda *a: None)
    first = iso.start([str(iso.folder / "python.exe"), "-c",
                       "import os, threading, time\nfor _ in range(3): threading.Thread(target=time.sleep, args=(30,), daemon=True).start()\n"
                       "print(os.getpid(), flush=True); time.sleep(30)"], {}, MEMORY)
    try:
        pid = int(first.stdout.readline())
        tids = threads_of(pid)
        process, reached = inside(iso, REACH.replace("PID", str(pid)).replace("TIDS", str(tids)))
        assert process == "no" and len(tids) >= 4
        assert int(reached) == 0 if guarded else int(reached) > 0
    finally:
        first.close()


# ---------------------------------------------------------------- the real reader
@pytest.fixture
def wired(iso, monkeypatch):
    monkeypatch.setattr(container, "current", lambda: iso)
    monkeypatch.setattr(runner, "_worker_cmd", lambda: [str(iso.folder / "python.exe"), "-B", "-m", "shiva.metadata.worker"])
    return iso


def picture():
    from PIL import Image
    exif = Image.Exif(); exif[0x010F] = "SomeCamera"
    b = io.BytesIO()
    Image.new("RGB", (8, 8), (1, 2, 3)).save(b, "JPEG", exif=exif.tobytes())
    return b.getvalue()


def test_it_cleans_the_same_way(wired):
    data = picture()
    ask = {"op": "clean", "format": "jpeg", "options": {}}
    head, raw = runner._call_worker(ask, data, None, 60, isolated=True)
    assert head["ok"] and b"SomeCamera" in data and b"SomeCamera" not in raw
    assert runner._call_worker(ask, data, None, 60, isolated=False)[1] == raw


def test_a_trial_start_says_whether_isolation_works(wired, monkeypatch):
    assert runner.can_isolate() and not wired._running
    monkeypatch.setattr(wired, "start", lambda *_a: (_ for _ in ()).throw(OSError("no")))
    assert not runner.can_isolate()


def test_the_second_attempt_comes_after_the_helper_in_the_way_has_ended(wired, monkeypatch):
    """The wait must not hold the lock that the ending helper needs."""
    other = wired.start([str(wired.folder / "python.exe"), "-c", "input()"], {}, MEMORY)
    monkeypatch.setattr(container, "wait_idle", wired.wait_idle)
    real, tries = wired.start, []

    def start(*a):
        tries.append(len(wired._running))
        if len(tries) == 1:
            threading.Timer(0.3, other.close).start()
            raise OSError("locked")
        return real(*a)
    monkeypatch.setattr(wired, "start", start)
    assert runner.can_isolate() and tries == [1, 0]


def test_from_source_there_is_no_isolation():
    with pytest.raises(CleanError) as e:
        runner._call_worker({"op": "clean", "format": "jpeg"}, b"x", None, 60, isolated=True)
    assert e.value.code == errors.NOT_ISOLATED


@pytest.mark.parametrize("code, not_isolated", [("raise SystemExit(3)", True),
                                                ("import os, sys; os.write(1, b'SHIVA-READY\\n'); sys.stdin.buffer.read(); raise SystemExit(3)", False)])
def test_only_a_failure_before_the_file_was_sent_counts_as_not_isolated(wired, monkeypatch, code, not_isolated):
    monkeypatch.setattr(runner, "_worker_cmd", lambda: [str(wired.folder / "python.exe"), "-c", code])
    with pytest.raises(CleanError) as e:
        runner._call_worker({"op": "clean", "format": "jpeg"}, b"x", None, 60, isolated=True)
    assert (e.value.code == errors.NOT_ISOLATED) is not_isolated


# ---------------------------------------------------------------- what is changed and taken back
def test_the_profile_is_there_only_while_a_helper_runs(iso):
    a, b = (iso.start([str(iso.folder / "python.exe"), "-c", "input()"], {}, MEMORY) for _ in range(2))
    assert profile_exists()
    a.close()
    assert profile_exists()
    b.close()
    assert not profile_exists()


def test_only_the_listed_files_get_an_entry(iso):
    inside(iso, "print(1)")
    listed = set((iso.folder / container.LIST).read_text(encoding="utf-8").split("\n")) - {""}
    assert opened(iso) == listed


def test_the_last_copy_of_the_program_takes_the_entries_back(iso):
    other = container.Isolation(iso.folder)
    inside(iso, "print(1)"); inside(other, "print(1)")
    other.shutdown()
    assert inside(iso, "print(1)") == ["1"]
    with pytest.raises(OSError, match="closing"):
        other.start([str(iso.folder / "python.exe")], {}, MEMORY)


def test_a_crash_is_repaired_but_not_under_a_running_copy(iso):
    crashed = container.Isolation(iso.folder)
    crashed._use()
    crashed._file.close(); crashed._file = None        # Windows drops the locks of a process that ends
    container._create_profile()
    iso._use()
    container.Isolation(iso.folder).repair()
    assert opened(iso)
    iso._file.close(); iso._file = None
    container.Isolation(iso.folder).repair()
    assert not opened(iso) and not profile_exists()


def test_shutdown_ends_running_helpers(iso):
    p = iso.start([str(iso.folder / "python.exe"), "-c", "import time; time.sleep(60)"], {}, MEMORY)
    iso.shutdown()
    assert p.wait(5) is not None


def test_two_threads_may_start_at_once(iso):
    got = []
    ts = [threading.Thread(target=lambda: got.append(inside(iso, "print(1)"))) for _ in range(6)]
    [t.start() for t in ts]; [t.join(60) for t in ts]
    assert got == [["1"]] * 6


# ---------------------------------------------------------------- refusals
@pytest.fixture
def small(tmp_path):
    folder = tmp_path / "prog"
    folder.mkdir()
    for n in ("a.dll", "b.dll"):
        (folder / n).write_bytes(b"x")
    return folder


def test_links_get_no_entry_and_a_grant_that_fails_is_taken_back(small, tmp_path):
    out = tmp_path / "outside"; out.mkdir()
    (out / "private.txt").write_text("private", encoding="utf-8")
    os.link(out / "private.txt", small / "hard.dll")
    subprocess.run(["cmd", "/c", "mklink", "/J", str(small / "sub"), str(out)], check=True, capture_output=True)
    box = container.Isolation(small)
    before = acls(small), acls(out)
    for bad in ("hard.dll", "sub/private.txt"):
        with pytest.raises(OSError, match="link"):
            box._grant(["a.dll", "b.dll", bad])
        assert (acls(small), acls(out)) == before
    box._grant(["a.dll"])
    assert box.sid in acls(small)["a.dll"]
    box._take_back(["a.dll"])
    assert (acls(small), acls(out)) == before
    os.rmdir(small / "sub")


def test_a_drive_without_access_lists_is_refused_before_anything_changes(small, monkeypatch):
    (small / container.LIST).write_text("a.dll\n", encoding="utf-8")
    before = acls(small)
    monkeypatch.setattr(sandbox._k32, "GetVolumeInformationByHandleW", lambda *a: 1, raising=False)     # no flag is set
    with pytest.raises(OSError, match="keeps no access lists"):
        container.Isolation(small)._use()
    assert acls(small) == before


@pytest.mark.parametrize("line", ["../x.dll", "a/../../x", "C:/x.dll", "/x", "a.dll:stream", "age/age.exe", "AGE/age.exe", "a" + chr(92) + "b", "a//b", container.LIST, "shiva-settings.ini"])
def test_the_list_names_only_plain_paths(line):
    with pytest.raises(OSError):
        container.check_list(["ok.dll", line])


def test_an_empty_list_is_refused():
    with pytest.raises(OSError):
        container.check_list(["", " "])


@pytest.mark.parametrize("folder", [Path(sys.base_prefix), Path(__file__).resolve().parent.parent, Path(tempfile.gettempdir())])
def test_other_folders_are_never_opened(folder):
    with pytest.raises(OSError, match="not a folder of the built program"):
        container.Isolation(folder)


def test_an_entry_of_somebody_else_stays(small):
    box = container.Isolation(small)
    r = subprocess.run(["icacls", str(small / "b.dll"), "/grant", "*S-1-1-0:(R)"], capture_output=True)
    assert r.returncode == 0
    box._grant(["b.dll"]); box._take_back(["b.dll"])
    assert ";;;WD)" in acls(small)["b.dll"]
    assert container._without_entry("D:(A;;FR;;;S-1-2)(A;;FR;;;S-1-22)", "S-1-2") == "D:(A;;FR;;;S-1-22)"


@pytest.mark.parametrize("text", ["D:NO_ACCESS_CONTROL", "D:(A;;FA;;;OW)(XA;;FR;;;WD;(Member_of {SID(BA)}))"])
def test_an_access_list_that_is_not_understood_is_left_alone(small, text):
    def raw():
        h = container._open(str(small / "b.dll"), container._READ_CONTROL)
        size = w.DWORD()
        sandbox._adv.GetKernelObjectSecurity(h, 4, None, 0, ctypes.byref(size))
        buf = ctypes.create_string_buffer(size.value)
        assert sandbox._adv.GetKernelObjectSecurity(h, 4, buf, size, ctypes.byref(size))
        sandbox._k32.CloseHandle(h)
        return buf.raw
    sd = w.LPVOID()
    assert sandbox._adv.ConvertStringSecurityDescriptorToSecurityDescriptorW(text, 1, ctypes.byref(sd), None)
    h = container._open(str(small / "b.dll"), container._READ_CONTROL | container._WRITE_DAC)
    assert sandbox._adv.SetKernelObjectSecurity(h, 4, sd)
    sandbox._k32.CloseHandle(h); sandbox._k32.LocalFree(sd)
    before = raw()
    with pytest.raises(OSError, match="not understood"):
        container.Isolation(small)._grant(["b.dll"])
    assert raw() == before


def test_a_helper_with_a_right_to_the_network_is_refused(iso, monkeypatch):
    class Capability(ctypes.Structure):
        _fields_ = [("sid", w.LPVOID), ("attributes", w.DWORD)]
    sid, caps = w.LPVOID(), sandbox._CAPS
    assert ctypes.WinDLL("advapi32").ConvertStringSidToSidW("S-1-15-3-1", ctypes.byref(sid))
    one = Capability(sid, 4)
    monkeypatch.setattr(sandbox, "_CAPS", lambda own, *_a: caps(own, ctypes.addressof(one), 1, 0))
    with pytest.raises(OSError, match="rights it must not have"):
        inside(iso, "print(1)")
    sandbox._k32.LocalFree(sid)


# ---------------------------------------------------------------- the lock, damage and what a crash leaves
def listed(folder, *names):
    (folder / container.LIST).write_text("\n".join(names or ("a.dll", "b.dll")) + "\n", encoding="utf-8")


def child(code, *args):
    env = os.environ | {"PYTHONPATH": str(Path(container.__file__).parents[1])}
    return subprocess.Popen([sys._base_executable, "-B", "-c", "import os, sys\nfrom shiva import container, sandbox\n" + code, *map(str, args)],
                            env=env, stdout=subprocess.PIPE, text=True)


def test_two_copies_that_start_and_close_together(runtime):
    before = acls(runtime)
    code = """
for _ in range(10):
    box = container.Isolation(sys.argv[1])
    p = box.start([sys.argv[1] + '/python.exe', '-c', 'print(1)'], {}, 1 << 30)
    p.stdin.close(); assert p.stdout.read().split() == [b'1']; p.close(); box.shutdown()
print('done')"""
    both = [child(code, runtime) for _ in range(2)]
    assert [p.communicate(timeout=60)[0].split() for p in both] == [["done"], ["done"]]
    assert acls(runtime) == before


@pytest.mark.parametrize("change", range(1, 5))
def test_a_kill_between_two_changes_is_repaired(small, change):
    listed(small)
    before = acls(small)
    p = child("""
n, write = 0, container._write_entries
def dying(h, text):
    global n
    n += 1
    if n == int(sys.argv[2]): os._exit(9)
    write(h, text)
container._write_entries = dying
box = container.Isolation(sys.argv[1]); box._use(); box.shutdown()""", small, change)
    p.communicate(timeout=30)
    assert p.returncode == 9
    assert change == 1 or acls(small) != before
    container.Isolation(small).repair()
    assert acls(small) == before


def test_repair_goes_through_the_whole_list(small):
    before = acls(small)
    box = container.Isolation(small)
    box._grant(["b.dll"])
    listed(small, "gone.dll", "a.dll", "b.dll")
    box.repair()
    after = acls(small); after.pop(container.LIST)
    assert after == before


def test_a_damaged_list_is_an_ordinary_refusal(small):
    (small / container.LIST).write_bytes(b"a.dll\n\xff\xfe")
    box = container.Isolation(small)
    for call in (box._use, box._use, box.repair):
        with pytest.raises(OSError):
            call()
    assert box._file is None
    box.shutdown()


@pytest.mark.parametrize("call", ["_use", "repair", "shutdown"])
def test_a_hanging_copy_does_not_hold_this_one_for_long(small, call):
    listed(small)
    box = container.Isolation(small)
    if call == "shutdown":
        box._use()
    p = child("""
import time
box = container.Isolation(sys.argv[1]); box._file = open(box.folder / container.LIST, 'rb')
assert box._hold(container._CHANGE, True, 1); print('held', flush=True); time.sleep(7)""", small)
    try:
        assert p.stdout.readline().strip() == "held"
        t = time.monotonic()
        try:
            getattr(box, call)()
        except OSError:
            pass
        assert time.monotonic() - t < 4 and box._file is None
    finally:
        p.kill(); p.communicate()
    container.Isolation(small).repair()
    assert not opened(box)


def test_the_program_folder_may_be_reached_through_a_junction(iso, tmp_path):
    way = tmp_path / "way"
    subprocess.run(["cmd", "/c", "mklink", "/J", str(way), str(iso.folder)], check=True, capture_output=True)
    box = container.Isolation(way)
    try:
        assert run(lambda c: box.start([str(way / "python.exe"), "-c", c], {}, MEMORY), "print(1)") == ["1"]
        assert opened(box)
    finally:
        box.shutdown()
        os.rmdir(way)


def test_a_start_that_fails_leaves_nothing_and_the_next_one_tries_again(iso):
    with pytest.raises(OSError):
        iso.start([str(iso.folder / "missing.exe")], {}, MEMORY)
    assert iso._file is None and not opened(iso)
    assert inside(iso, "print(1)") == ["1"]


def test_shutdown_waits_for_a_helper_that_is_being_closed(iso, monkeypatch):
    p = iso.start([str(iso.folder / "python.exe"), "-c", "input()"], {}, MEMORY)
    then = p.on_close
    p.on_close = lambda helper: (time.sleep(0.5), then(helper))
    t = threading.Thread(target=p.close); t.start()
    time.sleep(0.1)
    iso.shutdown()
    assert not profile_exists()
    t.join(10)
