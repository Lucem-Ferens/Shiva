"""Independent steps, freely combined: Clean, Encrypt. Qt-free.

  clean only            -> NAME.cleaned.EXT next to the original (all results go to opts.out_dir when set)
  clean + encrypt       -> NAME.cleaned.EXT.age (cleaned bytes never touch the disk)
  encrypt only          -> NAME.age (files and folders)
The originals are only read. Files ending in .age are decrypted (decrypt_age) or refused."""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import agecli, creds, jobs, stages
from .jobs import JobResult
from .stages import CLEAN, NULL
from .metadata import CleanCancelled, Unsupported, runner


@dataclass
class StepOptions:
    clean: bool = False
    encrypt: bool = True
    decrypt_age: bool = True              # False: a .age file is refused here (Clean page)
    allow_unclean: bool = False           # encrypt files that cannot be cleaned (marked NOT cleaned)
    keep_orientation: bool = False
    keep_icc: bool = False
    jpeg_mode: str = "reencode"           # reencode | lossless (the image data is kept as it is)
    jpeg_subsampling: str = "source"      # source | 420 (re-encode only)
    unknown_members: str = "abort"      # files that hold others (_HOLDERS): abort | omit | keep parts that cannot be cleaned
    out_dir: Path | None = None           # save results here instead of next to the original (None = next to it)
    listed: tuple[Path, ...] = ()         # everything in the lists of the window: the clean-up before a run leaves it alone
    isolated: bool = True                 # False: the user agreed to read the files of this run without isolation
    pdf_categories: dict[str, list[str]] = field(default_factory=dict)   # str(path) -> keys to remove (PDF and Office)


def needs_passphrase(paths: list[Path], opts: StepOptions) -> bool:
    return any(Path(p).suffix.lower() == ".age" for p in paths) or opts.encrypt


_OFFICE = ("docx", "xlsx", "pptx", "odt", "ods", "odp")
_HOLDERS = _OFFICE + ("zip", "epub", "svg")       # may hold a part that cannot be cleaned
KEPT_UNCLEAN = "parts left as they are (NOT fully cleaned)"


def _kept(outcome) -> list[str]:
    k = _labels(outcome.kept)
    if outcome.kept_unclean:
        k.append(KEPT_UNCLEAN)
    return k


def _clean_options(p: Path, opts: StepOptions, fmt: str | None) -> dict:
    o: dict = {"keep_orientation": opts.keep_orientation, "keep_icc": opts.keep_icc,
               "jpeg_mode": opts.jpeg_mode, "jpeg_subsampling": opts.jpeg_subsampling}
    if fmt in _HOLDERS:
        o["unknown_members"] = opts.unknown_members
    if fmt == "pdf":
        chosen = opts.pdf_categories.get(str(p))
        o["categories"] = chosen if chosen is not None else [c["key"] for c in runner.scan_categories(p, isolated=opts.isolated) if c.get("default_checked", True)]
    elif fmt in _OFFICE:
        chosen = opts.pdf_categories.get(str(p))
        if chosen is not None:      # no choice: the cleaner uses the default-ticked categories
            o["categories"] = chosen
    return o


def _labels(keys: list[str]) -> list[str]:
    from .metadata.pdf import _LABELS  # PDF categories are stored as keys; the UI shows plain-language labels
    return [_LABELS.get(k, k) for k in keys]


def _describe(outcome) -> str:
    from .metadata.pdf import _LABELS  # PDF categories are stored as keys; show the plain-language label
    parts = []
    if outcome.removed:
        parts.append("removed: " + ", ".join(_LABELS.get(k, k) for k in outcome.removed))
    if outcome.kept:
        parts.append("kept: " + ", ".join(_LABELS.get(k, k) for k in outcome.kept))
    parts += outcome.warnings
    return "".join("; " + x for x in parts)     # "" when the lists are empty: whether anything changed is the bytes' business


def run_steps(paths: list[Path], passphrase: str, opts: StepOptions,
              log: Callable[[str], None] = lambda s: None, cancel: threading.Event | None = None,
              progress: Callable[[int, int], None] = lambda d, t: None) -> list[JobResult]:
    from . import clean_pipeline
    results: list[JobResult] = []
    sweep_problems = jobs.sweep_leftovers(paths, opts.out_dir, log, opts.listed)     # also for runs that only clean
    for i, p in enumerate(paths):
        p = Path(p)
        progress(i, len(paths))
        rec = stages.make(p, opts)
        if cancel is not None and cancel.is_set():
            results.append(JobResult(p, False, "Cancelled before start; nothing changed", cancelled=True))
            results[-1].stages = rec.freeze(results[-1])
            log(f"SKIP {p.name}: cancelled")
            continue
        try:
            results.append(_one(p, passphrase, opts, cancel, clean_pipeline, rec))
        except (agecli.Cancelled, CleanCancelled) as e:
            results.append(jobs.note_cleanup(JobResult(p, False, "Cancelled; partial output removed", cancelled=True,
                                                       error_kind="cancelled"), getattr(e, "cleanup_problems", [])))
        except Unsupported as e:
            results.append(JobResult(p, False, f"Not cleaned: {e}. Nothing was changed.", error_kind="unsupported",
                                     error_code=getattr(e, "code", None)))
        except Exception as e:
            results.append(jobs.failure(p, e))
        results[-1].stages = rec.freeze(results[-1])
        log(f"{'OK  ' if results[-1].ok else 'FAIL'} {p.name}: {results[-1].message}")
    progress(len(paths), len(paths))
    jobs.report_leftovers(results, sweep_problems, log)
    return results


def _one(p: Path, pw, opts: StepOptions, cancel, clean_pipeline, rec=NULL) -> JobResult:
    if p.suffix.lower() == ".age":
        if opts.decrypt_age:                             # decrypt, never combined with other steps
            return jobs.run_jobs([p], pw, cancel=cancel, out_dir=opts.out_dir, sweep=False)[0]
        return JobResult(p, False, "This is an encrypted .age file: it can only be decrypted. "
                                   "Nothing was changed.", error_kind="unsupported")
    if not opts.clean:
        if opts.encrypt:
            return jobs.run_jobs([p], pw, cancel=cancel, out_dir=opts.out_dir, sweep=False, rec=rec)[0]
        return JobResult(p, False, "No step selected")
    if p.is_dir():
        return JobResult(p, False, "Folders cannot be cleaned yet; untick Clean to encrypt a folder")
    if opts.encrypt:
        status, fmt = runner.classify(p)
        copts = _clean_options(p, opts, fmt) if status == "supported" else {}
        r = clean_pipeline.clean_encrypt_verify(p, pw, copts, opts.allow_unclean, cancel, opts.out_dir, rec=rec, isolated=opts.isolated)
        cred = creds.as_cred(pw)
        lead = "Cleaned, encrypted" if r.cleaned else "Encrypted WITHOUT cleaning"
        checked = "and verified" if cred.can_verify else "but not opened to check"
        msg = f"{lead} {checked} -> {r.output.name}"
        if r.unchanged:
            lead = "Cleaning would not change the file" if r.outcome is not None and r.outcome.kept_unclean else "Nothing to remove"
            msg = f"{lead}; " + ("encrypted and verified" if cred.can_verify else "encrypted, not opened to check")
            msg += f" -> {r.output.name}"
        if r.outcome is not None:
            msg += _describe(r.outcome)
        msg += "".join(f"; NOTE: {n}" for n in r.notes)
        usual = f"{p.stem}.cleaned{p.suffix}.age" if r.cleaned else p.name + ".age"
        taken = jobs.usual_item(r.output, usual)
        return JobResult(p, True, msg, created=r.output,
                         renamed=taken is not None, usual=taken, unchanged=r.unchanged,
                         warnings=(r.outcome.warnings if r.outcome else []) + r.notes + jobs._stream_note(p),
                         kept=_kept(r.outcome) if r.outcome else [],
                         removed=_labels(r.outcome.removed) if r.outcome else [],
                         changed=_labels(r.outcome.content_changed) if r.outcome else [],
                         key_mode=cred.is_keys, **jobs._key_facts(cred, r.output))
    # clean only; the original is never touched
    status, fmt = runner.classify(p)
    if status != "supported":
        raise Unsupported(fmt)
    rec.begin(CLEAN)
    res = runner.clean_file(p, _clean_options(p, opts, fmt), cancel, opts.out_dir, isolated=opts.isolated)
    rec.done(CLEAN)
    if res.unchanged:
        lead = "Cleaning would not change the file" if res.outcome.kept_unclean else "Nothing to remove"
        msg = f"{lead}; no copy was saved"
    else:
        assert res.output is not None        # only an unchanged file has no copy
        msg = f"Cleaned -> {res.output.name}"
    msg += _describe(res.outcome)
    taken = jobs.usual_item(res.output, runner.clean_name(p).name)
    return JobResult(p, True, msg, created=res.output,
                     warnings=list(res.outcome.warnings), kept=_kept(res.outcome),
                     removed=_labels(res.outcome.removed), changed=_labels(res.outcome.content_changed),
                     unchanged=res.unchanged, renamed=taken is not None, usual=taken)
