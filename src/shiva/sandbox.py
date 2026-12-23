"""Start the cleaning helper with its limits already in place (Windows).

The helper is created suspended, inside its own job, with process mitigations and only its own input and output. Windows is
then asked whether it is in the job and has the mitigations; only after that does the first instruction of the helper run. If
Windows refuses any limit, the helper is ended and start() raises OSError: there is no start with fewer limits.

These limits make an attack on a file parser harder. They do not keep the helper from reading the user's files or using
the network; only a start inside a container does (see container.py).

On other systems start() is a plain subprocess, so that the tests run there."""
from __future__ import annotations

import os
import subprocess
import sys

SUPPORTED = os.name == "nt"
KEEP_ENV = ("SystemRoot", "SystemDrive")       # what Windows and the runtime need; nothing else is passed on

if os.name == "nt":
    import ctypes
    import msvcrt
    from ctypes import wintypes as w

    from .winjob import _EXT, _k32, _JOB_OBJECT_LIMIT_ACTIVE_PROCESS, _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE, _JOB_OBJECT_LIMIT_PROCESS_MEMORY

    _adv = ctypes.WinDLL("advapi32", use_last_error=True)
    _P = ctypes.POINTER
    _k32.CreateProcessW.argtypes = [w.LPCWSTR, w.LPWSTR, w.LPVOID, w.LPVOID, w.BOOL, w.DWORD, w.LPVOID, w.LPCWSTR, w.LPVOID, w.LPVOID]
    _k32.CreatePipe.argtypes = [_P(w.HANDLE), _P(w.HANDLE), w.LPVOID, w.DWORD]
    _k32.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
    _k32.CreateFileW.restype = w.HANDLE
    _k32.GetModuleFileNameW.argtypes = [w.HMODULE, w.LPWSTR, w.DWORD]
    _k32.GetModuleFileNameW.restype = w.DWORD
    _k32.SetHandleInformation.argtypes = [w.HANDLE, w.DWORD, w.DWORD]
    _k32.ResumeThread.argtypes = [w.HANDLE]
    _k32.ResumeThread.restype = w.DWORD
    _k32.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    _k32.WaitForSingleObject.restype = w.DWORD
    _k32.GetExitCodeProcess.argtypes = [w.HANDLE, _P(w.DWORD)]
    _k32.TerminateProcess.argtypes = [w.HANDLE, w.UINT]
    _k32.GetCurrentProcess.restype = w.HANDLE
    _k32.LocalFree.argtypes = [w.LPVOID]
    _k32.LocalFree.restype = w.LPVOID
    _k32.InitializeProcThreadAttributeList.argtypes = [w.LPVOID, w.DWORD, w.DWORD, _P(ctypes.c_size_t)]
    _k32.UpdateProcThreadAttribute.argtypes = [w.LPVOID, w.DWORD, ctypes.c_size_t, w.LPVOID, ctypes.c_size_t, w.LPVOID, w.LPVOID]
    _k32.DeleteProcThreadAttributeList.argtypes = [w.LPVOID]
    _k32.DeleteProcThreadAttributeList.restype = None
    _k32.GetProcessMitigationPolicy.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, ctypes.c_size_t]
    _adv.OpenProcessToken.argtypes = [w.HANDLE, w.DWORD, _P(w.HANDLE)]
    _adv.GetTokenInformation.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD, _P(w.DWORD)]
    _adv.SetTokenInformation.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD]
    _adv.ConvertSidToStringSidW.argtypes = [w.LPVOID, _P(w.LPWSTR)]
    _adv.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [w.LPCWSTR, w.DWORD, _P(w.LPVOID), w.LPVOID]
    _adv.GetSecurityDescriptorDacl.argtypes = [w.LPVOID, _P(w.BOOL), _P(w.LPVOID), _P(w.BOOL)]

    # PROC_THREAD_ATTRIBUTE_*
    _HANDLE_LIST, _MITIGATION, _CONTAINER, _JOB_LIST, _CHILD_POLICY = 0x00020002, 0x00020007, 0x00020009, 0x0002000D, 0x0002000E
    _FLAGS = sum(1 << n for n in (
        12,       # end the process when its heap is damaged
        24,       # strict handle checks
        32,       # no legacy extension points
        36,       # no dynamic code
        48,       # fonts only from the installed set
        52, 56))  # no program files from network paths, none that a low-integrity process wrote
    # PROCESS_MITIGATION_POLICY number -> bits that must be set; the heap option has no query
    _POLICIES = {2: 1, 3: 3, 6: 1, 9: 1, 10: 3, 13: 1}
    _UI_LIMITS = 0xFF           # no clipboard, no foreign windows, no desktop switch, no global atoms, no logoff ...
    _CREATE = 0x00080000 | 0x400 | 0x8 | 0x4      # attribute list, Unicode environment, detached from the console, suspended

    class _SA(ctypes.Structure):
        _fields_ = [("nLength", w.DWORD), ("lpSecurityDescriptor", w.LPVOID), ("bInheritHandle", w.BOOL)]

    class _SI(ctypes.Structure):
        _fields_ = [("cb", w.DWORD), ("r1", w.LPWSTR), ("desktop", w.LPWSTR), ("title", w.LPWSTR), ("x", w.DWORD), ("y", w.DWORD),
                    ("xs", w.DWORD), ("ys", w.DWORD), ("xc", w.DWORD), ("yc", w.DWORD), ("fill", w.DWORD), ("flags", w.DWORD),
                    ("show", w.WORD), ("cb2", w.WORD), ("r2", w.LPVOID), ("hin", w.HANDLE), ("hout", w.HANDLE), ("herr", w.HANDLE)]

    class _SIEX(ctypes.Structure):
        _fields_ = [("si", _SI), ("attrs", w.LPVOID)]

    class _CAPS(ctypes.Structure):
        _fields_ = [("sid", w.LPVOID), ("capabilities", w.LPVOID), ("count", w.DWORD), ("reserved", w.DWORD)]

    class _PI(ctypes.Structure):
        _fields_ = [("process", w.HANDLE), ("thread", w.HANDLE), ("pid", w.DWORD), ("tid", w.DWORD)]

    def _need(ok, what: str) -> None:
        if not ok:
            code = ctypes.get_last_error()
            raise OSError(None, f"{what}: {ctypes.FormatError(code).strip()}", None, code)

    def _token_info(process, what: int):
        """GetTokenInformation about the token of a process, as a buffer."""
        token = w.HANDLE()
        _need(_adv.OpenProcessToken(process, 0x8, ctypes.byref(token)), "OpenProcessToken")
        try:
            size = w.DWORD()
            _adv.GetTokenInformation(token, what, None, 0, ctypes.byref(size))
            buf = ctypes.create_string_buffer(max(size.value, 8))
            _need(_adv.GetTokenInformation(token, what, buf, len(buf), ctypes.byref(size)), "GetTokenInformation")
            return buf
        finally:
            _k32.CloseHandle(token)

    def sid_text(sid) -> str:
        text = w.LPWSTR()
        _need(_adv.ConvertSidToStringSidW(sid, ctypes.byref(text)), "ConvertSidToStringSidW")
        out = text.value
        _k32.LocalFree(ctypes.cast(text, w.LPVOID))
        return out or ""

    def _user_sid() -> str:
        return sid_text(ctypes.cast(_token_info(_k32.GetCurrentProcess(), 1), _P(w.LPVOID))[0])

    def _job(memory: int):
        h = _k32.CreateJobObjectW(None, None)
        _need(h, "CreateJobObjectW")
        info = _EXT()
        info.BasicLimitInformation.LimitFlags = (_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | _JOB_OBJECT_LIMIT_PROCESS_MEMORY
                                                 | _JOB_OBJECT_LIMIT_ACTIVE_PROCESS)
        info.BasicLimitInformation.ActiveProcessLimit = 1
        info.ProcessMemoryLimit = memory
        ui = w.DWORD(_UI_LIMITS)
        try:
            _need(_k32.SetInformationJobObject(h, 9, ctypes.byref(info), ctypes.sizeof(info)), "job limits")
            _need(_k32.SetInformationJobObject(h, 4, ctypes.byref(ui), ctypes.sizeof(ui)), "job limits for windows")
        except OSError:
            _k32.CloseHandle(h)
            raise
        return h

    def _only_the_user(process, descriptor) -> None:
        """Threads the helper starts later get the descriptor of the process too: no other helper may open them."""
        token, present, dacl, default = w.HANDLE(), w.BOOL(), w.LPVOID(), w.BOOL()
        _need(_adv.GetSecurityDescriptorDacl(descriptor, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(default)), "access list")
        _need(_adv.OpenProcessToken(process, 0x80 | 0x8, ctypes.byref(token)), "OpenProcessToken")
        try:
            _need(_adv.SetTokenInformation(token, 6, ctypes.byref(dacl), ctypes.sizeof(dacl)), "default access list")
        finally:
            _k32.CloseHandle(token)

    def _verify(process, job, container: str | None) -> None:
        """Ask Windows whether the limits are really there; container: the identity it must have."""
        if container is not None:
            if not ctypes.cast(_token_info(process, 29), _P(w.DWORD))[0]:           # TokenIsAppContainer
                raise OSError("the helper is not in a container")
            if ctypes.cast(_token_info(process, 30), _P(w.DWORD))[0]:               # TokenCapabilities: their number
                raise OSError("the container has rights it must not have")
            if sid_text(ctypes.cast(_token_info(process, 31), _P(w.LPVOID))[0]) != container:
                raise OSError("the helper is in another container")
        inside = w.BOOL()
        _need(_k32.IsProcessInJob(process, job, ctypes.byref(inside)), "IsProcessInJob")
        if not inside.value:
            raise OSError("the helper is not in its job")
        for policy, bits in _POLICIES.items():
            got = w.DWORD()
            _need(_k32.GetProcessMitigationPolicy(process, policy, ctypes.byref(got), ctypes.sizeof(got)), "GetProcessMitigationPolicy")
            if got.value & bits != bits:
                raise OSError(f"a limit of the helper is missing ({policy})")

    def program_path() -> str:
        """The full path of the running program, as Windows knows it."""
        buf = ctypes.create_unicode_buffer(32768)
        n = _k32.GetModuleFileNameW(None, buf, len(buf))
        _need(0 < n < len(buf), "GetModuleFileNameW")
        return buf.value

    class Helper:
        """The part of subprocess.Popen that the runner uses."""

        def __init__(self, process, job, stdin, stdout):
            self._handle, self._job_handle, self.stdin, self.stdout = process, job, stdin, stdout
            self.returncode: int | None = None
            self.on_close = None                # called once, after the helper has ended

        def wait(self, timeout: float | None = None) -> int:
            if self.returncode is None:
                if _k32.WaitForSingleObject(self._handle, 0xFFFFFFFF if timeout is None else int(timeout * 1000)):
                    raise subprocess.TimeoutExpired("helper", timeout or 0)
                code = w.DWORD()
                _need(_k32.GetExitCodeProcess(self._handle, ctypes.byref(code)), "GetExitCodeProcess")
                self.returncode = code.value
            return self.returncode

        def poll(self) -> int | None:
            try:
                return self.wait(0)
            except subprocess.TimeoutExpired:
                return None

        def kill(self) -> None:
            if self.returncode is None and self._job_handle:
                _k32.TerminateProcess(self._handle, 1)

        def close(self) -> None:
            """End the helper if it still runs. The process handle itself stays until this object goes: a reader may wait on it."""
            job, self._job_handle = self._job_handle, None
            if job:
                _k32.CloseHandle(job)           # the last handle of the job: Windows ends what is in it
                then, self.on_close = self.on_close, None
                if then is not None:
                    _k32.WaitForSingleObject(self._handle, 5000)
                    then(self)

        def __del__(self):
            self.close()
            if self._handle:
                _k32.CloseHandle(self._handle)
                self._handle = None

    def start(cmd: list[str], env: dict[str, str], memory: int, cwd: str | None = None, container=None) -> Helper:
        """Start cmd with its limits. env is all the helper gets besides KEEP_ENV. container: (SID, the same as text)."""
        keep = KEEP_ENV + (("LOCALAPPDATA",) if container else ())      # Windows starts no container without it
        env = {k: os.environ[k] for k in keep if k in os.environ} | env
        block = ctypes.create_unicode_buffer("".join(f"{k}={env[k]}\0" for k in sorted(env, key=str.upper)) + "\0")
        descriptor = w.LPVOID()
        text = f"D:P(A;;GA;;;{_user_sid()})(A;;GA;;;SY)"
        _need(_adv.ConvertStringSecurityDescriptorToSecurityDescriptorW(text, 1, ctypes.byref(descriptor), None), "access list")
        pi = _PI()
        ours: list = []         # closed when something fails
        theirs: list = []       # the helper's ends of the pipes: closed here in any case
        attrs = None
        try:
            inherit = _SA(ctypes.sizeof(_SA), None, True)
            in_r, in_w, out_r, out_w = (w.HANDLE() for _ in range(4))
            _need(_k32.CreatePipe(ctypes.byref(in_r), ctypes.byref(in_w), ctypes.byref(inherit), 1 << 20), "CreatePipe")
            theirs.append(in_r); ours.append(in_w)
            _need(_k32.CreatePipe(ctypes.byref(out_r), ctypes.byref(out_w), ctypes.byref(inherit), 1 << 20), "CreatePipe")
            theirs.append(out_w); ours.append(out_r)
            for h in (in_w, out_r):
                _need(_k32.SetHandleInformation(h, 1, 0), "SetHandleInformation")
            # messages go nowhere: without a third handle Python code that prints an error would write it into the answer
            nul = w.HANDLE(_k32.CreateFileW("NUL", 0x40000000, 3, ctypes.byref(inherit), 3, 0, None))
            _need(nul.value != w.HANDLE(-1).value, "NUL")
            theirs.append(nul)
            job = w.HANDLE(_job(memory))
            ours.append(job)

            handles, jobs = (w.HANDLE * 3)(in_r, out_w, nul), (w.HANDLE * 1)(job)
            flags, no_child = ctypes.c_uint64(_FLAGS), w.DWORD(1)
            values: list = [(_HANDLE_LIST, handles), (_JOB_LIST, jobs), (_MITIGATION, flags), (_CHILD_POLICY, no_child)]
            if container:
                values.append((_CONTAINER, _CAPS(container[0], None, 0, 0)))
            size = ctypes.c_size_t()
            _k32.InitializeProcThreadAttributeList(None, len(values), 0, ctypes.byref(size))
            attrs = ctypes.create_string_buffer(size.value)
            if not _k32.InitializeProcThreadAttributeList(attrs, len(values), 0, ctypes.byref(size)):
                attrs = None
                _need(False, "InitializeProcThreadAttributeList")
            for key, value in values:
                _need(_k32.UpdateProcThreadAttribute(attrs, 0, key, ctypes.byref(value), ctypes.sizeof(value), None, None), "limits of the helper")

            si = _SIEX()
            si.si.cb, si.si.flags = ctypes.sizeof(_SIEX), 0x100
            si.si.hin, si.si.hout, si.si.herr = in_r, out_w, nul
            si.attrs = ctypes.cast(attrs, w.LPVOID)
            guarded = _SA(ctypes.sizeof(_SA), descriptor, False)
            line = ctypes.create_unicode_buffer(subprocess.list2cmdline(cmd))
            _need(_k32.CreateProcessW(cmd[0], line, ctypes.byref(guarded), ctypes.byref(guarded), True, _CREATE, block, cwd,
                                      ctypes.byref(si), ctypes.byref(pi)), "the helper could not be started")
            _only_the_user(pi.process, descriptor)
            _verify(pi.process, job, container[1] if container else None)
            _need(_k32.ResumeThread(pi.thread) != 0xFFFFFFFF, "ResumeThread")
            fd = msvcrt.open_osfhandle(in_w.value or 0, 0)
            ours.remove(in_w)                      # belongs to the file object from here on
            stdin = open(fd, "wb", buffering=0)
            fd = msvcrt.open_osfhandle(out_r.value or 0, os.O_RDONLY)
            ours.remove(out_r)
            stdout = open(fd, "rb")
            return Helper(pi.process, job, stdin, stdout)
        except BaseException:
            if pi.process:
                _k32.TerminateProcess(pi.process, 1)
                _k32.CloseHandle(pi.process)
            for h in ours:
                _k32.CloseHandle(h)
            raise
        finally:
            if pi.thread:
                _k32.CloseHandle(pi.thread)
            for h in theirs:
                _k32.CloseHandle(h)
            if attrs is not None:
                _k32.DeleteProcThreadAttributeList(attrs)
            _k32.LocalFree(descriptor)
else:
    def program_path() -> str:
        return os.path.abspath(sys.argv[0])

    class Helper(subprocess.Popen):
        def close(self) -> None:
            if self.poll() is None:
                self.kill()

    def start(cmd: list[str], env: dict[str, str], memory: int, cwd: str | None = None, container=None) -> Helper:
        return Helper(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env={**os.environ, **env}, cwd=cwd)
