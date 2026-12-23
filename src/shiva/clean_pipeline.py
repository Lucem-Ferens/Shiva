"""Full pipeline for one file: clean in memory, encrypt the cleaned bytes (no cleaned plaintext on disk), trial-decrypt.
The original is only read.

Unsupported files are refused unless allow_unclean is set; those are encrypted as they are and marked NOT cleaned.
With recipient keys and no key file there is no trial decrypt: the output is not verified."""
from __future__ import annotations

import hashlib
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path

from . import agecli, creds, output
from .metadata import CleanOutcome, Unsupported, runner
from .stages import CLEAN, ENCRYPT, NULL, VERIFY


@dataclass
class CleanEncryptResult:
    output: Path
    outcome: CleanOutcome | None          # None when the file was encrypted without cleaning
    cleaned: bool
    notes: list[str] = field(default_factory=list)
    unchanged: bool = False               # the cleaned bytes equal the original's: the original bytes were encrypted


def clean_encrypt_verify(src: Path, passphrase: str, options: dict | None = None, allow_unclean: bool = False,
                         cancel: threading.Event | None = None,
                         out_dir: Path | None = None, rec=NULL, *, isolated: bool = True) -> CleanEncryptResult:
    cred = creds.as_cred(passphrase)
    cred.preflight()        # unusable recipients, or a key file that is not one of them: refused before any work
    src = Path(src)
    base = output.dest_dir(src, out_dir)
    notes: list[str] = []
    status, fmt = runner.classify(src)
    outcome: CleanOutcome | None = None
    unchanged = False
    if status == "supported":
        stem, tail = f"{src.stem}.cleaned", src.suffix + ".age"
        data, snap = runner.read_snapshot(src)
        rec.begin(CLEAN)
        outcome = runner.clean_bytes(data, fmt, options or {}, cancel, isolated=isolated)
        rec.done(CLEAN)
        unchanged = runner.mark_unchanged(outcome, data)    # decided here, from the bytes: the encrypted bytes are the original's
        plain = outcome.data
    elif allow_unclean:
        stem, tail = src.stem, src.suffix + ".age"
        notes.append(f"NOT cleaned: {fmt}. Metadata, file name, size and times of this file are unchanged.")
        rec.skip(CLEAN)
        st = os.stat(src)
        snap = (st.st_size, st.st_mtime_ns)
        plain = None
    else:
        raise Unsupported(fmt)

    part = output.part_for(base / (stem + tail))
    try:
        rec.begin(ENCRYPT)
        if plain is not None:
            want = cred.encrypt_stream(lambda w: w.write(plain), part, cancel)
            if want != hashlib.sha256(plain).hexdigest():
                raise agecli.AgeError("internal check failed: encrypted bytes differ from the cleaned bytes", "verify_failed")
        else:
            want = cred.encrypt_file(src, part, cancel)
        rec.done(ENCRYPT)
        if cred.can_verify:
            rec.begin(VERIFY)
            got = cred.verify_file(part, cancel)
            if got != want:
                raise agecli.AgeError("verification failed: decrypted output differs from what was encrypted", "verify_failed")
        else:
            rec.skip(VERIFY)
        now = os.stat(src)
        if (now.st_size, now.st_mtime_ns) != tuple(snap):
            raise agecli.AgeError("source file changed while it was being processed; no encrypted file was saved", "changed_during_run")
        ident = output.identity(part)
        dst, _ = output.publish_numbered(part, base, stem, tail)     # dst: the file this run wrote, whatever its number
    except BaseException as e:
        if not isinstance(e, agecli.OutputExists):
            output.discard_part(part)       # only age ciphertext: a leftover is harmless, so it is not reported as readable data
        raise
    if not output.intact(dst, ident):
        raise agecli.AgeError(f"{dst.name} changed after it was written", "changed_after_verify")
    if cred.can_verify:
        rec.done(VERIFY)
    return CleanEncryptResult(dst, outcome, status == "supported", notes, unchanged)
