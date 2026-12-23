"""The launcher of the cleaning helper: limits are tried from inside, and the same attempt without the launcher must succeed."""
import json
import os
import subprocess
import sys
import time

import pytest

from shiva import winjob

if os.name != "nt":
    pytest.skip("Windows limits", allow_module_level=True)

from shiva import sandbox  # noqa: E402

PYTHON = getattr(sys, "_base_executable", None) or sys.executable
MEMORY = 1 << 30


def inside(code, data=b"", env=None):
    p = sandbox.start([PYTHON, "-I", "-c", code], env or {}, MEMORY)
    try:
        p.stdin.write(data); p.stdin.close()
        out = p.stdout.read()
        return p.wait(30), out.decode()
    finally:
        p.close()


def outside(code):
    r = subprocess.run([PYTHON, "-I", "-c", code], capture_output=True, timeout=60)
    return r.returncode, r.stdout.decode()


ATTEMPTS = {
    "another program": """
import subprocess, sys
try:
    subprocess.run([sys.executable, '-I', '-c', 'pass'], check=True); print('yes')
except OSError: print('no')""",
    "code made at run time": """
import ctypes
k = ctypes.WinDLL('kernel32'); k.VirtualAlloc.restype = ctypes.c_void_p
print('yes' if k.VirtualAlloc(None, 4096, 0x3000, 0x40) else 'no')""",
    "memory over the limit": """
try:
    x = bytearray(1500 << 20); print('yes')
except MemoryError: print('no')""",
}


@pytest.mark.parametrize("what", ATTEMPTS)
def test_the_helper_cannot(what):
    assert outside(ATTEMPTS[what]) == (0, "yes\r\n")          # without the launcher it works, so a "no" means the limit
    assert inside(ATTEMPTS[what]) == (0, "no\r\n")


def test_input_and_output_and_nothing_else_of_the_environment(monkeypatch):
    monkeypatch.setenv("AGE_PASSPHRASE", "secret")
    code, out = inside("import os, sys, json; print(json.dumps([sys.stdin.buffer.read().decode(), dict(os.environ)]))", b"hello", {"ONE": "1"})
    data, env = json.loads(out)
    assert code == 0 and data == "hello" and env["ONE"] == "1"
    assert {k.upper() for k in env} <= {"ONE", *(k.upper() for k in sandbox.KEEP_ENV)}


def test_error_messages_do_not_get_into_the_answer():
    assert inside("import sys; print('noise', file=sys.stderr); sys.stderr.flush(); print('answer')") == (0, "answer\r\n")


def test_the_path_of_the_program():
    assert os.path.samefile(sandbox.program_path(), PYTHON)


def test_it_starts_while_this_process_is_in_its_own_job():
    assert winjob.adopt_self()
    assert inside("print('ok')") == (0, "ok\r\n")


OWN_LISTS = """
import ctypes, threading
from ctypes import wintypes as w
k, a = ctypes.WinDLL('kernel32'), ctypes.WinDLL('advapi32')
k.GetCurrentProcess.restype = k.GetCurrentThread.restype = w.HANDLE
a.GetKernelObjectSecurity.argtypes = [w.HANDLE, w.DWORD, w.LPVOID, w.DWORD, ctypes.POINTER(w.DWORD)]
a.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [w.LPVOID, w.DWORD, w.DWORD, ctypes.POINTER(w.LPWSTR), w.LPVOID]
def show(h):
    b, n, t = ctypes.create_string_buffer(4096), w.DWORD(), w.LPWSTR()
    assert a.GetKernelObjectSecurity(h, 4, b, 4096, ctypes.byref(n))
    assert a.ConvertSecurityDescriptorToStringSecurityDescriptorW(b, 1, 4, ctypes.byref(t), None)
    print(';'.join(sorted(x.split(';')[-1].rstrip(')') for x in t.value.split('(')[1:])))
show(k.GetCurrentProcess()); show(k.GetCurrentThread())
t = threading.Thread(target=lambda: show(k.GetCurrentThread())); t.start(); t.join()"""


def test_only_the_user_and_the_system_may_open_the_helper_and_its_later_threads():
    code, out = inside(OWN_LISTS)
    lists = out.split()
    assert code == 0 and len(lists) == 3 and len(set(lists)) == 1
    me = sandbox._user_sid()
    names = {me, "LA"} if me.endswith("-500") else {me}       # Windows writes the built-in administrator as LA
    got = set(lists[0].split(";"))
    assert len(got) == 2 and "SY" in got and got - {"SY"} <= names
    assert set(outside(OWN_LISTS)[1].split()[-1].split(";")) != got        # usually the logon session is there too


@pytest.fixture
def started(monkeypatch):
    """The process handles of helpers that start() made and gave up."""
    seen = []
    real = sandbox._only_the_user

    def spy(process, descriptor):
        copy = sandbox.w.HANDLE()
        me = sandbox._k32.GetCurrentProcess()
        sandbox._k32.DuplicateHandle.argtypes = [sandbox.w.HANDLE] * 3 + [sandbox._P(sandbox.w.HANDLE), sandbox.w.DWORD, sandbox.w.BOOL, sandbox.w.DWORD]
        assert sandbox._k32.DuplicateHandle(me, process, me, sandbox.ctypes.byref(copy), 0, False, 2)
        seen.append(copy)
        real(process, descriptor)
    monkeypatch.setattr(sandbox, "_only_the_user", spy)
    yield seen
    for h in seen:
        sandbox._k32.CloseHandle(h)


@pytest.mark.parametrize("how", ["a flag is missing", "not in the job", "the access list is refused"])
def test_a_missing_limit_ends_the_helper_before_it_runs(monkeypatch, started, tmp_path, how):
    mark = tmp_path / "ran"
    if how == "a flag is missing":
        monkeypatch.setattr(sandbox, "_FLAGS", sandbox._FLAGS & ~(1 << 36))
    elif how == "not in the job":
        monkeypatch.setattr(sandbox._k32, "IsProcessInJob", lambda p, j, out: 1, raising=False)
    else:
        monkeypatch.setattr(sandbox._adv, "SetTokenInformation", lambda *a: 0, raising=False)
    with pytest.raises(OSError):
        sandbox.start([PYTHON, "-I", "-c", f"open({str(mark)!r}, 'w')"], {}, MEMORY)
    assert len(started) == 1 and sandbox._k32.WaitForSingleObject(started[0], 5000) == 0      # ended
    time.sleep(0.2)
    assert not mark.exists()


def test_a_program_that_is_not_there():
    with pytest.raises(OSError, match="could not be started"):
        sandbox.start([PYTHON + ".missing"], {}, MEMORY)


def test_close_ends_a_helper_that_still_runs():
    p = sandbox.start([PYTHON, "-I", "-c", "import time; time.sleep(60)"], {}, MEMORY)
    assert p.poll() is None
    with pytest.raises(subprocess.TimeoutExpired):
        p.wait(0.05)
    p.close()
    assert p.wait(5) is not None
    p.kill(); p.close()                    # both may come again
