"""Encrypt -> verify (trial decrypt). The original is only read.

Safety rules:
- The output counts as verified only after a streamed trial decryption reproduces the SHA-256 of the bytes that were
  encrypted, and the source file is unchanged (size and mtime) since it was read. On any failure only our own part file
  is removed.
- Output is written to a hidden ".<random>.shiva-part" file and moved to its final
  name only after verification, through `output.publish_numbered`, which never overwrites
  an existing file (see output.py).
- No plaintext probe file is ever written (the trial decrypt is hashed in memory).
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

from . import agecli, creds, output
from .stages import ENCRYPT, NULL, VERIFY


def decrypt_file(src: Path, passphrase: str, cancel: threading.Event | None = None,
                 out_dir: Path | None = None) -> Path:
    """Decrypt NAME.age to NAME next to it (or in out_dir). Never overwrites; removes partial output on failure."""
    src = Path(src)
    if src.suffix.lower() != ".age":
        raise ValueError("not an .age file")
    base = output.dest_dir(src, out_dir)
    target = Path(src.with_suffix("").name)
    output.check_result_name(target.name)
    part = output.part_for(base / target.name)
    try:
        creds.as_cred(passphrase).decrypt_file(src, part, cancel)
        dst, _ = output.publish_numbered(part, base, target.stem, target.suffix)
    except BaseException as e:
        if not isinstance(e, agecli.OutputExists):  # never clean up a file we did not create
            output.attach(e, output.discard_part(part))
        raise
    return dst


def encrypt_verify(src: Path, passphrase: str, cancel: threading.Event | None = None,
                   out_dir: Path | None = None, rec=NULL) -> Path:
    src = Path(src)
    cred = creds.as_cred(passphrase)
    cred.preflight()        # unusable recipients, or a key file that is not one of them: refused before any work
    base = output.dest_dir(src, out_dir)
    stem, tail = src.stem, src.suffix + ".age"
    snap = os.stat(src)
    part = output.part_for(base / (stem + tail))
    try:
        rec.begin(ENCRYPT)
        want = cred.encrypt_file(src, part, cancel)
        rec.done(ENCRYPT)
        if cred.can_verify:
            rec.begin(VERIFY)
            got = cred.verify_file(part, cancel)
            if got != want:
                raise agecli.AgeError("verification failed: decrypted output differs from original", "verify_failed")
        else:
            rec.skip(VERIFY)
        now = os.stat(src)
        if (now.st_size, now.st_mtime_ns) != (snap.st_size, snap.st_mtime_ns):
            raise agecli.AgeError("source file changed while it was being encrypted; no encrypted file was saved", "changed_during_run")
        ident = output.identity(part)
        dst, _ = output.publish_numbered(part, base, stem, tail)     # dst: the file this run wrote, whatever its number
    except BaseException as e:
        if not isinstance(e, agecli.OutputExists):  # never clean up a file we did not create
            output.discard_part(part)       # only age ciphertext: a leftover is harmless, so it is not reported as readable data
        raise
    if not output.intact(dst, ident):
        raise agecli.AgeError(f"{dst.name} changed after it was written", "changed_after_verify")
    if cred.can_verify:
        rec.done(VERIFY)
    return dst
