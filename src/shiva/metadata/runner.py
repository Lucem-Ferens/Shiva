"""Run the cleaner in a worker subprocess (container, job object, timeout, cancel) and publish the result file.

Every function that reads a file takes `isolated`. True, the default: in the container, or CleanError with the code
NOT_ISOLATED before any byte of the file was sent. False: without the container, only after the user agreed to it.

The worker never sees the passphrase: it gets only the few environment variables that Windows needs."""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from .. import container, errors, output, sandbox
from . import PDF_SLOW, CleanCancelled, CleanError, CleanOutcome, Unsupported, dispatch, worker

MAX_BYTES = 256 * 1024 * 1024   # in-memory cap; larger files are Unsupported for now (no disk staging yet)
TIMEOUT_S = 120.0
START_S = 30.0                    # an isolated helper that has not reported ready by then counts as not isolated
IDLE_S = 5.0                      # wait this long for other helpers before the second attempt to isolate one
UNHIDE_TIMEOUT_S = 300.0          # a file is checked several times; the helper gives up by itself before this
MEMORY_LIMIT = 2 * 1024 * 1024 * 1024   # per worker process; a user-visible trade-off
MIN_RESPONSE_CAP = 256 * 1024 * 1024   # the window never reads more than this from the helper (or 32 times the file, if larger)
MAX_RESPONSE_CAP = 1024 * 1024 * 1024  # and never more than this


def _worker_cmd() -> list[str]:
    if "__compiled__" in globals():  # Nuitka build: the exe dispatches --clean-worker in __main__
        # sys.executable is not reliable in a Nuitka build, and argv[0] can lack the ".exe": ask Windows
        return [sandbox.program_path(), "--clean-worker"]
    # the real interpreter: the one of a virtual environment only starts it as a second process, which is not allowed
    python = getattr(sys, "_base_executable", None) or sys.executable
    return [python, "-P", "-s", "-m", "shiva.metadata.worker"]  # -P: never import from the cwd


def _call_worker(request: dict, data: bytes, cancel: threading.Event | None, timeout: float,
                 cap: int | None = None, *, isolated: bool) -> tuple[dict, bytes]:
    until = time.monotonic() + timeout
    try:
        return _call_once(request, data, cancel, timeout, cap, isolated)
    except CleanError as e:
        if e.code != errors.NOT_ISOLATED:
            raise
        # another helper can be in the way (it may lock a file that this one needs): once more when they have ended
        container.wait_idle(IDLE_S, cancel)
        if cancel is not None and cancel.is_set():
            raise CleanCancelled("Cancelled") from None
        left = until - time.monotonic()
        if left <= 0:
            raise
    return _call_once(request, data, cancel, left, cap, isolated)


def can_isolate(cancel: threading.Event | None = None) -> bool:
    """Start an isolated helper for real, without a file. Asked before a run, so that the question comes once."""
    try:
        _call_worker({"op": "scan", "format": ""}, b"", cancel, 2 * START_S, isolated=True)
    except CleanCancelled:
        raise
    except CleanError as e:
        return e.code != errors.NOT_ISOLATED        # one that was isolated and failed later says nothing against isolation
    return True


def _call_once(request: dict, data: bytes, cancel: threading.Event | None, timeout: float, cap: int | None,
               isolated: bool) -> tuple[dict, bytes]:
    env: dict[str, str] = {}
    if "__compiled__" not in globals():
        # The worker finds the package through the same sys.path entries we use (dev/test runs only).
        env["PYTHONPATH"] = os.pathsep.join(p for p in sys.path if p)
        env |= {k: v for k, v in os.environ.items() if k.startswith("COVERAGE_PROCESS")}
    # The helper is contained before its first instruction (see sandbox.py). If Windows refuses any limit, stop here
    # instead of running without it.
    try:
        proc = container.current().start(_worker_cmd(), env, MEMORY_LIMIT) if isolated else sandbox.start(_worker_cmd(), env, MEMORY_LIMIT)
    except OSError as e:
        if isolated:
            raise CleanError(f"The file reader could not be isolated: {e}", code=errors.NOT_ISOLATED) from e
        raise CleanError("Windows would not apply the safety limits to the cleaning helper, so cleaning was stopped "
                         "before the file was read") from e
    try:
        return _talk(proc, request, data, cancel, timeout, cap, isolated)
    finally:
        proc.close()


def _talk(proc, request: dict, data: bytes, cancel, timeout: float, cap: int | None = None,
          isolated: bool = False) -> tuple[dict, bytes]:
    payload = worker._frame(request, data)
    box: dict = {}

    if cap is None:
        cap = min(MAX_RESPONSE_CAP, MEMORY_LIMIT, max(MIN_RESPONSE_CAP, 32 * len(data)))

    def feed():
        try:
            proc.stdin.write(payload)
            proc.stdin.close()
        except (OSError, ValueError):                # the helper ended early or was killed
            pass

    def talk():
        try:
            if proc.stdout.read(len(worker.READY)) != worker.READY:      # nothing is sent to a helper that did not start
                proc.kill()
                proc.wait(10)
                return
            box["sent"] = True
            threading.Thread(target=feed, daemon=True).start()
            buf = bytearray()
            while True:
                c = proc.stdout.read(1 << 20)
                if not c:
                    break
                buf += c
                if len(buf) > cap:                       # a hostile or broken helper cannot fill the window's memory
                    box["too_big"] = True
                    proc.kill()
                    break
            box["out"] = bytes(buf)
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
        except Exception as e:  # pipe closed because we killed it
            box["err"] = e

    t = threading.Thread(target=talk, daemon=True)
    t.start()
    deadline = time.monotonic() + timeout
    ready_by = time.monotonic() + START_S
    while t.is_alive():
        t.join(0.1)
        if cancel is not None and cancel.is_set():
            proc.kill(); t.join(2)
            raise CleanCancelled("Cancelled")
        if isolated and not box.get("sent") and time.monotonic() > min(ready_by, deadline):
            proc.kill(); t.join(2)
            break
        if time.monotonic() > deadline:
            proc.kill(); t.join(2)
            raise CleanError("Cleaning took too long and was stopped; the file may be damaged or hostile", code=PDF_SLOW if request["format"] == "pdf" else None)
    if isolated and not box.get("sent"):         # only here: once the file was sent, a failure is never a reason to do without
        raise CleanError("The file reader did not start in isolation", code=errors.NOT_ISOLATED)
    if box.get("too_big"):
        raise CleanError("The cleaning helper returned far more data than expected and was stopped; the file was not changed")
    out = box.get("out")
    if not out or proc.returncode != 0:
        raise CleanError("The cleaning helper stopped unexpectedly; the file was not changed")
    try:
        header, payload = worker.parse_frame(out)
    except (ValueError, UnicodeDecodeError):
        raise CleanError("The cleaning helper sent an answer that could not be read; the file was not changed") from None
    return worker.sanitize_response(header), payload


def classify(path: Path) -> tuple[str, str | None]:
    """('supported'|'unsupported', format-or-reason). Runs in the window, so nothing is unpacked or parsed: for the ZIP
    family the type is what the file seems to be, and the helper settles it when the file is cleaned (dispatch.settle)."""
    with open(path, "rb") as f:
        return classify_file(f, Path(path).stat().st_size)


def classify_file(f, size: int) -> tuple[str, str | None]:
    """classify() for a file that is already open (a held file cannot be opened a second time)."""
    f.seek(0)
    head = f.read(2048)
    zipped = head[:2] == b"PK"
    if size > MAX_BYTES:
        return "unsupported", (f"File larger than {MAX_BYTES // (1024 * 1024)} MB cannot be cleaned yet"
                               if zipped or dispatch.detect_head(head) else dispatch.NOT_SUPPORTED)
    fmt = dispatch.zip_type(f) if zipped else dispatch.detect_head(head)
    if fmt is None:
        return "unsupported", dispatch.NOT_SUPPORTED
    return "supported", fmt


def scan_categories(path: Path, cancel: threading.Event | None = None, *, isolated: bool = True) -> list[dict]:
    status, fmt = classify(path)
    if status != "supported":
        raise Unsupported(fmt)
    data = Path(path).read_bytes()
    hdr, _ = _call_worker({"op": "scan", "format": fmt}, data, cancel, TIMEOUT_S, isolated=isolated)
    if not hdr.get("ok"):
        raise CleanError(hdr.get("error", "scan failed"))
    return hdr["categories"]


def inspect_bytes(data: bytes, cancel: threading.Event | None = None, timeout: float = TIMEOUT_S, *, isolated: bool = True) -> dict:
    """Text in a PDF that a program reads and a person does not see (see pdf_hidden). "incomplete" is True when a part of
    the answer was missing or cut."""
    hdr, _ = _call_worker({"op": "inspect", "format": "pdf"}, data, cancel, timeout, isolated=isolated)
    if not hdr.get("ok") or "inspection" not in hdr:
        exc = Unsupported if hdr.get("kind") == "unsupported" else CleanError
        raise exc(hdr.get("error", "The check failed"), code=hdr.get("code"))
    return hdr["inspection"]


def unhide_bytes(data: bytes, faint: bool = False, cancel: threading.Event | None = None,
                 timeout: float = UNHIDE_TIMEOUT_S, *, isolated: bool = True) -> tuple[bytes, dict]:
    """(copy of a PDF without its hidden text, report), see pdf_unhide. Raises when there is no copy that passed the check."""
    hdr, payload = _call_worker({"op": "unhide", "format": "pdf", "options": {"faint": faint}}, data, cancel, timeout, isolated=isolated)
    if not hdr.get("ok"):
        exc = Unsupported if hdr.get("kind") == "unsupported" else CleanError
        raise exc(hdr.get("error", "No copy was made"), code=hdr.get("code"))
    if not hdr.get("copy") or not payload.startswith(b"%PDF-"):
        raise CleanError("No copy was made: the answer of the helper was not complete")
    return payload, hdr["copy"]


def page_picture(data: bytes, number: int, cancel: threading.Event | None = None,
                 timeout: float = TIMEOUT_S, *, isolated: bool = True) -> tuple[int, int, bytes]:
    """(width, height, red-green-blue bytes) of one page of a PDF, counted from 1, see pdf_view."""
    hdr, raw = _call_worker({"op": "page", "format": "pdf", "page": number}, data, cancel, timeout, cap=3 * worker.MAX_PICTURE + 65536,
                            isolated=isolated)
    if not hdr.get("ok"):
        exc = Unsupported if hdr.get("kind") == "unsupported" else CleanError
        raise exc(hdr.get("error", "The page could not be drawn"), code=hdr.get("code"))
    w, h = hdr.get("size") or (0, 0)
    if not 0 < w * h <= worker.MAX_PICTURE or max(w, h) > worker.MAX_SIDE or len(raw) != w * h * 3:
        raise CleanError("The page could not be drawn: the answer of the helper was not complete")
    return w, h, raw


def clean_bytes(data: bytes, fmt: str, options: dict, cancel: threading.Event | None = None,
                timeout: float = TIMEOUT_S, *, isolated: bool = True) -> CleanOutcome:
    hdr, payload = _call_worker({"op": "clean", "format": fmt, "options": options}, data, cancel, timeout, isolated=isolated)
    if not hdr.get("ok"):
        exc = Unsupported if hdr.get("kind") == "unsupported" else CleanError
        raise exc(hdr.get("error", "cleaning failed"), code=hdr.get("code"))
    return CleanOutcome(payload, hdr["removed"], hdr["kept"], hdr["content_changed"], hdr["warnings"],
                        hdr.get("kept_unclean", []))


@dataclass
class CleanFileResult:
    source: Path
    output: Path | None                  # None when nothing was written (`unchanged`)
    outcome: CleanOutcome
    snapshot: tuple[int, int] = (0, 0)   # (size, mtime_ns) of the source when it was read
    notes: list[str] = field(default_factory=list)
    unchanged: bool = False              # the cleaned bytes equal the original's: no copy was written
    output_sha256: str = ""              # hex digest of the bytes written to `output`; "" when nothing was written


def clean_name(src: Path) -> Path:
    return src.with_name(f"{src.stem}.cleaned{src.suffix}")


def mark_unchanged(outcome: CleanOutcome, data: bytes) -> bool:
    """True when the cleaned bytes are byte-for-byte the original. Decided here, in the main process, from the two
    buffers; the worker's own lists are not trusted for it. In that case the lists of removals and content changes
    cannot be true, so they are cleared; what was kept, what could not be cleaned and the warnings stay."""
    if outcome.data != data:
        return False
    outcome.removed.clear()
    outcome.content_changed.clear()
    return True


def read_snapshot(src: Path) -> tuple[bytes, tuple[int, int]]:
    st = src.stat()
    data = src.read_bytes()
    st2 = src.stat()
    if (st.st_size, st.st_mtime_ns) != (st2.st_size, st2.st_mtime_ns) or len(data) != st.st_size:
        raise CleanError("The file changed while it was being read; nothing was done")
    return data, (st.st_size, st.st_mtime_ns)


def read_all(f, size: int) -> bytes:
    """The whole content of an open (held) file. Other programs cannot write to a held file, so the length is the only check."""
    f.seek(0)
    data = f.read()
    if len(data) != size:
        raise CleanError("The file could not be read completely; nothing was done")
    return data


ZONE = ":Zone.Identifier"         # the stream in which Windows marks a file that came from the internet


def zone_of(path: Path) -> int | None:
    """The zone number of that mark, or None. The rest of the stream can hold the download address and is not read on."""
    try:
        with open(f"{path}{ZONE}", "rb") as f:
            m = re.search(rb"^ZoneId=([0-9])\s*$", f.read(4096), re.M)
    except OSError:
        return None
    return int(m[1]) if m else None


def write_new(data: bytes, base: Path, stem: str, tail: str, zone: int | None = None) -> tuple[Path, bool, bool]:
    """Write data to a new file stem + tail in base; a taken name gets a number, nothing is ever overwritten. The file is
    read back and compared. Returns (path, whether a number was added, whether the zone mark is on it as asked)."""
    part = output.part_for(base / (stem + tail))
    created, marked = False, True
    try:
        with open(part, "xb") as f:
            created = True      # only a part file this call created is ever removed
            f.write(data)
            f.flush(); os.fsync(f.fileno())
        if part.stat().st_size != len(data):
            raise CleanError("Output size mismatch after writing; nothing was kept")
        if zone is not None:
            try:
                with open(f"{part}{ZONE}", "wb") as f:
                    f.write(b"[ZoneTransfer]\r\nZoneId=%d\r\n" % zone)
            except OSError:     # the drive keeps no such streams
                marked = False
        part_id = part.stat().st_ino        # the file's identity, to recognise it again after publishing
        final, numbered = output.publish_numbered(part, base, stem, tail)     # final: the file this run wrote, whatever its number
    except BaseException as e:
        if created:
            output.attach(e, output.discard_part(part))
        raise
    # read the published file back: it must be exactly the verified bytes before anyone relies on it
    try:
        back = final.read_bytes()
    except OSError as e:
        err = CleanError(f"{final.name} was written but could not be read back: {e.strerror or e}", code=errors.COPY_UNCHECKED)
        err.path = final
        raise err from e
    if hashlib.sha256(back).digest() != hashlib.sha256(data).digest():
        try:
            still_ours = part_id != 0 and final.stat().st_ino == part_id
        except OSError:
            still_ours = False
        if not still_ours:      # another program replaced it: that file is not ours to overwrite
            raise CleanError("The cleaned file was replaced by another program after it was written; "
                             "Shiva left it alone and nothing else was touched")
        err = CleanError("The cleaned file changed after it was written; it was removed and nothing else was touched")
        output.attach(err, output.discard_part(final))      # it holds cleaned plaintext: overwrite it, and report if that fails
        raise err
    return final, numbered, marked


def clean_file(src: Path, options: dict | None = None, cancel: threading.Event | None = None,
               out_dir: Path | None = None, *, isolated: bool = True) -> CleanFileResult:
    """Standalone cleaning: writes NAME.cleaned.EXT next to the source (or into out_dir); a taken name gets a number.
    Never overwrites, never touches the source. When the cleaned bytes equal the original nothing is written at all."""
    src = Path(src)
    options = options or {}
    base = output.dest_dir(src, out_dir)
    status, fmt = classify(src)
    if status != "supported":
        raise Unsupported(fmt)
    data, snap = read_snapshot(src)
    outcome = clean_bytes(data, fmt, options, cancel, isolated=isolated)
    if mark_unchanged(outcome, data):
        return CleanFileResult(src, None, outcome, snap, unchanged=True)     # before any part file exists
    final, _numbered, _marked = write_new(outcome.data, base, f"{src.stem}.cleaned", src.suffix)
    return CleanFileResult(src, final, outcome, snap, output_sha256=hashlib.sha256(outcome.data).hexdigest())
