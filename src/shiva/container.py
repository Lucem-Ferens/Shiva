"""Run the cleaning helper in a Windows AppContainer without capabilities (Windows only).

Inside, the helper has no network and can open only files that Windows opens to every app, and the shipped program files. For
the latter each file named in LIST gets one entry in its access list ("this container may read and run it"). Nothing else in the
folder gets one, so settings or key files kept beside the program stay closed; the age folder is left out as well.

What is changed on the machine is taken back: the container profile exists only while a helper runs, the entries go when the
last copy of the program that uses the folder closes, and repair() removes what a crash left.

Every doubt ends in OSError. The caller decides what that means; nothing here starts a helper with less."""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
from pathlib import Path, PurePosixPath
from typing import Any

from . import sandbox, settings

LIST = "isolation-files.txt"        # made by the build: the shipped files, one relative path per line
NAME = "Shiva.IsolatedFileReader"   # the same on every machine; what carries this name is ours to delete


def check_list(lines: list[str]) -> list[str]:
    """The paths of LIST; anything but a plain path below the program folder is refused."""
    out = [x.strip() for x in lines if x.strip()]
    for x in out:
        p = PurePosixPath(x)
        if chr(92) in x or ":" in x or p.is_absolute() or any(part in ("..", ".") for part in x.split("/")) or "" in x.split("/") \
                or p.parts[0].lower() == "age" or p.name.lower() in (LIST, settings.FILE_NAME):
            raise OSError(f"the list of program files names something it must not: {x[:80]}")
    if not out:
        raise OSError("the list of program files is empty")
    return out


if os.name == "nt":
    import ctypes
    import msvcrt
    from ctypes import wintypes as w

    from .sandbox import _P, _adv, _k32, _need

    _env = ctypes.WinDLL("userenv", use_last_error=True)
    _env.CreateAppContainerProfile.argtypes = [w.LPCWSTR, w.LPCWSTR, w.LPCWSTR, w.LPVOID, w.DWORD, _P(w.LPVOID)]
    _env.DeriveAppContainerSidFromAppContainerName.argtypes = [w.LPCWSTR, _P(w.LPVOID)]
    _env.DeleteAppContainerProfile.argtypes = [w.LPCWSTR]
    _adv.FreeSid.argtypes = [w.LPVOID]
    _adv.GetKernelObjectSecurity.argtypes = [w.HANDLE, w.DWORD, w.LPVOID, w.DWORD, _P(w.DWORD)]
    _adv.SetKernelObjectSecurity.argtypes = [w.HANDLE, w.DWORD, w.LPVOID]
    _adv.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [w.LPVOID, w.DWORD, w.DWORD, _P(w.LPWSTR), w.LPVOID]
    _k32.GetFinalPathNameByHandleW.argtypes = [w.HANDLE, w.LPWSTR, w.DWORD, w.DWORD]
    _k32.GetFinalPathNameByHandleW.restype = w.DWORD
    _k32.GetVolumeInformationByHandleW.argtypes = [w.HANDLE, w.LPWSTR, w.DWORD, w.LPVOID, w.LPVOID, _P(w.DWORD), w.LPWSTR, w.DWORD]
    _k32.LockFileEx.argtypes = [w.HANDLE, w.DWORD, w.DWORD, w.DWORD, w.DWORD, w.LPVOID]
    _k32.UnlockFileEx.argtypes = [w.HANDLE, w.DWORD, w.DWORD, w.DWORD, w.LPVOID]

    class _INFO(ctypes.Structure):
        _fields_ = [("attributes", w.DWORD), ("times", w.DWORD * 6), ("volume", w.DWORD), ("size_high", w.DWORD), ("size_low", w.DWORD),
                    ("links", w.DWORD), ("index_high", w.DWORD), ("index_low", w.DWORD)]

    class _OVERLAPPED(ctypes.Structure):
        _fields_ = [("a", ctypes.c_size_t), ("b", ctypes.c_size_t), ("offset", w.DWORD), ("offset_high", w.DWORD), ("event", w.HANDLE)]

    _k32.GetFileInformationByHandle.argtypes = [w.HANDLE, _P(_INFO)]
    _DACL = 4
    _READ_CONTROL, _WRITE_DAC, _READ_ATTRIBUTES = 0x20000, 0x40000, 0x80
    _AS_IT_IS = 0x00200000 | 0x02000000         # do not follow a link; folders too
    # locked bytes of LIST, held while the folder is used / while entries change; far behind its end, as nobody can read a locked byte
    _USE, _CHANGE = 0x40000000, 0x40000001
    _WAIT, _BRIEFLY = 2.0, 0.2                  # seconds; a copy that hangs must not hang this one

    # ---- one file
    def _open(path: str, access: int):
        h = _k32.CreateFileW(path, access, 7, None, 3, _AS_IT_IS, None)
        _need(h != w.HANDLE(-1).value, "a program file could not be opened")
        return h

    def _final(h) -> str:
        buf = ctypes.create_unicode_buffer(32768)
        n = _k32.GetFinalPathNameByHandleW(h, buf, len(buf), 0)
        _need(0 < n < len(buf), "GetFinalPathNameByHandleW")
        return buf.value

    def _entries(h) -> str:
        """The access list as text. Only plain "allow" and "deny" entries are understood."""
        size = w.DWORD()
        _adv.GetKernelObjectSecurity(h, _DACL, None, 0, ctypes.byref(size))
        buf = ctypes.create_string_buffer(size.value)
        _need(size.value and _adv.GetKernelObjectSecurity(h, _DACL, buf, size, ctypes.byref(size)), "access list")
        text = w.LPWSTR()
        _need(_adv.ConvertSecurityDescriptorToStringSecurityDescriptorW(buf, 1, _DACL, ctypes.byref(text), None), "access list")
        out = text.value or ""
        _k32.LocalFree(ctypes.cast(text, w.LPVOID))
        head, *entries = out.split("(")
        if not entries or not head.startswith("D:") or "NO_ACCESS" in head \
                or any(e.count(";") != 5 or not e.endswith(")") or e.split(";")[0] not in ("A", "D") for e in entries):
            raise OSError("a program file has an access list that is not understood")
        return out

    def _write_entries(h, text: str) -> None:
        head, rest = text.split("(", 1)
        if "AI" in head and "AR" not in head:
            head = head.replace("AI", "ARAI")   # keeps the mark that the inherited entries are inherited
        sd = w.LPVOID()
        _need(_adv.ConvertStringSecurityDescriptorToSecurityDescriptorW(f"{head}({rest}", 1, ctypes.byref(sd), None), "access list")
        try:
            _need(_adv.SetKernelObjectSecurity(h, _DACL, sd), "a program file could not be opened to the container")
        finally:
            _k32.LocalFree(sd)

    def _with_entry(text: str, sid: str) -> str:
        head, *entries = text.split("(")
        at = next((i for i, e in enumerate(entries) if "ID" in e.split(";")[1]), len(entries))      # before the inherited ones
        return "(".join([head, *entries[:at], f"A;;FRFX;;;{sid})", *entries[at:]])

    def _without_entry(text: str, sid: str) -> str:
        head, *entries = text.split("(")
        return "(".join([head, *(e for e in entries if e.rstrip(")").split(";")[-1] != sid)])

    # ---- the profile
    def _derive():
        sid = w.LPVOID()
        hr = _env.DeriveAppContainerSidFromAppContainerName(NAME, ctypes.byref(sid)) & 0xFFFFFFFF
        if hr:
            raise OSError(f"no identity for the container (0x{hr:08X})")
        return sid

    def _create_profile() -> None:
        sid = w.LPVOID()
        hr = _env.CreateAppContainerProfile(NAME, "Shiva file reader", "Isolated file reader of Shiva; exists only while it runs", None, 0,
                                            ctypes.byref(sid)) & 0xFFFFFFFF
        if hr not in (0, 0x800700B7):           # exists already: another copy of the program is running a helper
            raise OSError(f"the container could not be created (0x{hr:08X})")
        if hr == 0:
            _adv.FreeSid(sid)

    def _delete_profile() -> None:
        _env.DeleteAppContainerProfile(NAME)

    class Isolation:
        """The program folder as seen by the container, for one running copy of the program."""

        def __init__(self, folder: str | Path):
            self.folder = Path(folder).resolve()       # behind a junction: the drive that counts is the real one
            _may_change(self.folder)
            self._lock = threading.RLock()
            self._sid = _derive()
            self.sid = sandbox.sid_text(self._sid)
            self._file: Any = None              # LIST, open while the folder is used
            self._running: set = set()
            self._closed = False

        # ---- locks on LIST; Windows drops them when a process ends, however it ends
        def _hold(self, byte: int, exclusive: bool, seconds: float) -> bool:
            until = time.monotonic() + seconds
            flags = 1 | (2 if exclusive else 0)         # 1: do not wait
            while not _k32.LockFileEx(msvcrt.get_osfhandle(self._file.fileno()), flags, 0, 1, 0, ctypes.byref(_OVERLAPPED(offset=byte))):
                if time.monotonic() > until:
                    return False
                time.sleep(0.02)
            return True

        def _release(self, byte: int) -> None:
            _k32.UnlockFileEx(msvcrt.get_osfhandle(self._file.fileno()), 0, 1, 0, ctypes.byref(_OVERLAPPED(offset=byte)))

        # ---- the entries
        def _each(self, files: list[str], change) -> None:
            """change(handle, text) for each listed file, on the very file that was checked."""
            root_h = _open(str(self.folder), _READ_ATTRIBUTES)
            try:
                root = _final(root_h)
            finally:
                _k32.CloseHandle(root_h)
            for name in files:
                rel = name.replace("/", chr(92))
                h = _open(str(self.folder / name), _READ_CONTROL | _WRITE_DAC | _READ_ATTRIBUTES)
                try:
                    info = _INFO()
                    _need(_k32.GetFileInformationByHandle(h, ctypes.byref(info)), "GetFileInformationByHandle")
                    if info.attributes & 0x410 or info.links != 1 or _final(h).lower() != f"{root.rstrip(chr(92))}{chr(92)}{rel}".lower():
                        raise OSError(f"{name} is a link or lies outside the program folder")
                    change(h, _entries(h))
                finally:
                    _k32.CloseHandle(h)

        def _grant(self, files: list[str]) -> None:
            added: list[str] = []

            def add(h, text):
                if self.sid not in text:
                    _write_entries(h, _with_entry(text, self.sid))
                    added.append(current[0])
            current = [""]
            try:
                for name in files:
                    current[0] = name
                    self._each([name], add)
            except OSError:
                self._take_back(added)
                raise

        def _take_back(self, files: list[str]) -> None:
            """Writes only where the entry is, so it may go through files that never had one."""
            def drop(h, text):
                if self.sid in text:
                    _write_entries(h, _without_entry(text, self.sid))
            for name in files:
                try:
                    self._each([name], drop)
                except OSError:                 # gone or replaced since: the others still have to be done
                    continue

        def _files(self) -> list[str]:
            self._file.seek(0)
            try:
                return check_list(self._file.read().decode("utf-8").splitlines())
            except ValueError as e:
                raise OSError("the list of program files is damaged") from e

        def _use(self) -> None:
            """Open the folder to the container, once per run of the program."""
            if self._file is not None:
                return
            flags = w.DWORD()
            h = _open(str(self.folder), _READ_ATTRIBUTES)
            try:
                _need(_k32.GetVolumeInformationByHandleW(h, None, 0, None, None, ctypes.byref(flags), None, 0), "GetVolumeInformationByHandleW")
            finally:
                _k32.CloseHandle(h)
            if not flags.value & 0x8:
                raise OSError("this drive keeps no access lists")
            self._file = open(self.folder / LIST, "rb")
            try:
                files = self._files()
                if not self._hold(_CHANGE, True, _WAIT):
                    raise OSError("the program folder is locked by another copy of the program")
                try:
                    if not self._hold(_USE, False, _WAIT):
                        raise OSError("the program folder is locked by another program")
                    try:
                        self._grant(files)
                    except OSError:
                        pass                    # Windows may open the folder to every app; whether the helper starts decides
                finally:
                    self._release(_CHANGE)
            except OSError:
                self._file.close(); self._file = None
                raise

        def _leave(self) -> None:
            if self._file is None:
                return
            try:
                if self._hold(_CHANGE, True, _WAIT):         # else the next start repairs
                    self._release(_USE)
                    if self._hold(_USE, True, _BRIEFLY):     # nobody else uses this folder
                        self._take_back(self._files())
            finally:
                self._file.close(); self._file = None

        # ---- used by the runner
        def start(self, cmd: list[str], env: dict[str, str], memory: int) -> sandbox.Helper:
            with self._lock:
                if self._closed:
                    raise OSError("the program is closing")
                self._use()
                try:
                    helper = self._start(cmd, env, memory)
                except OSError:
                    if not self._running:
                        _delete_profile()
                        self._leave()                   # the next start opens the folder anew
                    raise
                self._running.add(helper)
                helper.on_close = self._ended
                return helper

        def _start(self, cmd: list[str], env: dict[str, str], memory: int) -> sandbox.Helper:
            for again in (True, False):
                _create_profile()
                try:
                    return sandbox.start(cmd, env, memory, cwd=str(self.folder), container=(self._sid, self.sid))
                except OSError as e:
                    if not again or getattr(e, "winerror", None) != 2:      # 2: another copy deleted the profile just now
                        raise
            raise AssertionError("not reached")

        def _ended(self, helper) -> None:
            with self._lock:
                self._running.discard(helper)
                if not self._running:
                    _delete_profile()           # with it goes the folder that helpers could write to

        def wait_idle(self, seconds: float, cancel: threading.Event | None = None) -> None:
            """Until no helper of this copy runs, at most so long. Holds no lock: a helper that ends needs it."""
            until = time.monotonic() + seconds
            while self._running and time.monotonic() < until and not (cancel is not None and cancel.is_set()):
                time.sleep(0.05)

        def shutdown(self) -> None:
            """End every helper and take back what was changed. No start is possible afterwards."""
            with self._lock:
                self._closed = True
                running = list(self._running)
            for helper in running:
                helper.close()
            until = time.monotonic() + 5
            while self._running and time.monotonic() < until:       # one that another thread is closing just now
                time.sleep(0.02)
            with self._lock:
                self._leave()

        def repair(self) -> None:
            """Take back what a crashed run left, unless another copy is using the folder."""
            with self._lock:
                if self._file is not None:
                    return
                self._file = open(self.folder / LIST, "rb")
                try:
                    if self._hold(_CHANGE, True, _WAIT) and self._hold(_USE, True, _BRIEFLY):
                        _delete_profile()
                        self._take_back(self._files())
                finally:
                    self._file.close(); self._file = None

    def _may_change(folder: Path) -> None:
        """Entries are written only in the folder of the built program, or below the temporary folder (tests)."""
        real = folder.resolve()
        if "__compiled__" in globals():
            ok = real == Path(sandbox.program_path()).resolve().parent
        else:
            ok = Path(tempfile.gettempdir()).resolve() in real.parents and Path(sys.base_prefix).resolve() not in (real, *real.parents)
        if not ok:
            raise OSError("not a folder of the built program")

    _current: Isolation | None = None
    _current_lock = threading.Lock()

    def current() -> Isolation:
        """The isolation of the running program. OSError when it runs from source: there are no shipped files."""
        global _current
        with _current_lock:
            if _current is None:
                if "__compiled__" not in globals():
                    raise OSError("started from source")
                _current = Isolation(Path(sandbox.program_path()).parent)
            return _current

    def wait_idle(seconds: float, cancel: threading.Event | None = None) -> None:
        if _current is not None:
            _current.wait_idle(seconds, cancel)

    def at_start() -> None:
        try:
            current().repair()
        except OSError:
            pass                                # nothing was ever changed, or it cannot be changed now either

    def at_end() -> None:
        if _current is not None:
            try:
                _current.shutdown()
            except OSError:
                pass                            # the next start tries again
else:
    def current() -> Any:
        raise OSError("only on Windows")

    def wait_idle(seconds: float, cancel: Any = None) -> None:
        return None

    def at_start() -> None:
        return None

    def at_end() -> None:
        return None
