"""Qt-free rules of the Shiva window: row facts, row notes, passphrase states, button labels, reasons, results.

Everything here is plain Python so it can be tested without a display. Nothing here parses `JobResult.message`;
result rows are built only from the structured fields."""
from __future__ import annotations

import os
import re
import stat as _stat
from dataclasses import dataclass, field, replace
from pathlib import Path

from . import key_model, shred, stages, storage
from .jobs import OUTPUT_EXISTS, JobResult
from .metadata import ARCHIVE_MEMBER, runner

TABS = ("clean", "encrypt", "shred")
TITLES = {"check": ("Check", ""), "clean": ("Clean metadata", ""), "encrypt": ("Encrypt", ""),
          "shred": ("Shred", "Overwrite and delete"),
          "settings": ("Settings", ""), "about": ("About", "")}
INFO_KEYS = ("settings", "about")      # sidebar pages that are not functions
VIEWS = ("check",) + TABS + INFO_KEYS   # every page in the order of the sidebar
MIN_PW = 8      # encrypting below this only WARNS; decrypting is never length-checked
SHORT_PW_WARNING = "⚠ Warning: short password. Use 8 or more characters."
_OFFLINE_ATTRS = 0x1000 | 0x40000 | 0x400000   # OFFLINE, RECALL_ON_OPEN, RECALL_ON_DATA_ACCESS (cloud placeholders)
_COUNT_CAP = 100_000

CLEAN_LIMITS = ("Cleaning removes known metadata only. Watermarks, visible content, the file name and its dates "
                "are not changed.")
SHRED_LINE = "Shredding is best effort: traces can remain."
ABOUT_LINK = "Learn about shredding"
WHY_LINK = "Learn why shredding can fail"
TRAILER = "Full-disk encryption is the stronger protection."
SHRED_AFTER_NOTE = "Starts only after a trial decrypt passes. Best effort: traces can remain."
SHRED_TITLE = "Shred %1?"
SHRED_BODY = ("They will be overwritten and deleted as far as the drive allows. Shiva keeps no copy and you can't "
              "undo this.")
PIPE_BODY = ("Each original is overwritten and deleted as far as the drive allows, once its encrypted file passes a trial "
             "decrypt. A failed check keeps it. You can't undo this.")
COPIES_BODY = ("Each cleaned copy is overwritten and deleted as far as the drive allows, once its encrypted file "
               "passes a trial decrypt. A failed check keeps it. You can't undo this.")
BOTH_BODY = ("Each item listed here is overwritten and deleted as far as the drive allows, once its encrypted file "
             "passes a trial decrypt. A failed check keeps it. You can't undo this.")
NOTE_CONTENT = ("If cleaning changes content in another way, that original is kept and the result says so.")
# Formats that can hold a JPEG which cleaning saves again (a document or archive may hold several).
JPEG_HOLDERS = ("jpeg", "webp", "docx", "xlsx", "pptx", "odt", "ods", "odp", "zip", "epub", "svg")
NOTE_JPEG = ("JPEG and lossy WebP images, including those inside documents and archives, are re-encoded with a small loss of quality. "
             "Shiva keeps no copy of the original images.")
DEFAULT_REENCODE = "Default: JPEG and WebP images are re-encoded (slight quality loss)"
NOTE_ARCHIVE = "Archives with parts left out lose those parts. Their originals are kept."
# Per-item risks: only locations worse than the NTFS baseline (SSD, removable, network, cloud, unknown drive).
# The universal journal / shadow-copy fact lives on the "About shredding" page, not on every item.
RISK_SSD = "Warning: on an SSD, so old data may stay on the drive."
RISK_REMOVABLE = "Warning: on a removable drive, so old data may stay on it."
RISK_NETWORK = "Warning: on a network drive, so the server may keep copies."
RISK_CLOUD = "Warning: in a cloud folder, so copies may stay online."
RISK_UNKNOWN = "Warning: on a drive of unknown type, so old data may stay on it."
RISK_SPECIAL = {                       # shred.special_kind: how Windows stores the file
    "compressed": "Warning: compressed by Windows, so old data may stay on the drive.",
    "sparse": "Warning: a sparse file, so old data may stay on the drive.",
    "encrypted": "Warning: encrypted by Windows (EFS), so old data may stay on the drive.",
}
RISK_SPECIAL_IN_FOLDER = {
    "compressed": "Warning: contains a file compressed by Windows, so old data may stay on the drive.",
    "sparse": "Warning: contains a sparse file, so old data may stay on the drive.",
    "encrypted": "Warning: contains a file encrypted by Windows (EFS), so old data may stay on the drive.",
}
WARNING_PREFIX = "Warning:"
RISK_CAUSE = {                         # risk sentence -> the short cause the result banner names once
    RISK_SSD: "on an SSD", RISK_REMOVABLE: "on a removable drive", RISK_NETWORK: "on a network drive",
    RISK_CLOUD: "in a cloud folder", RISK_UNKNOWN: "on a drive of unknown type",
    RISK_SPECIAL["compressed"]: "stored compressed by Windows", RISK_SPECIAL_IN_FOLDER["compressed"]: "contains a file compressed by Windows",
    RISK_SPECIAL["sparse"]: "stored as a sparse file", RISK_SPECIAL_IN_FOLDER["sparse"]: "contains a sparse file",
    RISK_SPECIAL["encrypted"]: "stored encrypted by Windows (EFS)",
    RISK_SPECIAL_IN_FOLDER["encrypted"]: "contains a file encrypted by Windows (EFS)",
}
LOST_PW = "If you lose this password, the files can't be opened."


def path_key(p) -> str:
    return os.path.normcase(os.path.abspath(p))


def human_size(n: int | None) -> str:
    if n is None:
        return "-"
    f = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if f < 1024 or unit == "GB":
            return f"{int(f)} B" if unit == "B" else f"{f:.1f} {unit}"
        f /= 1024
    return f"{n} B"


def display_path(path: Path | str, limit: int = 60) -> str:
    """The full path for a confirmation list, cut in the middle ("D:\\Data\\...\\old.txt") when longer than `limit`.
    Never empty: a drive root shows as the root itself. The untouched full path belongs in a tooltip."""
    s = str(path) or "?"
    if len(s) <= limit:
        return s
    head, tail = s[: (limit - 3) // 2], s[-((limit - 3) - (limit - 3) // 2):]
    return head + "..." + tail


def unit(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


# ---------------------------------------------------------------- facts about one listed path
@dataclass
class Facts:
    path: Path
    probed: bool = False
    exists: bool = True
    is_dir: bool = False
    is_age: bool = False
    size: int | None = None
    count: int | None = None            # items in a folder
    count_capped: bool = False
    counted: bool = False
    placeholder: bool = False           # cloud "online-only" file: never opened on add (would download it)
    classified: bool = False
    fmt_status: str | None = None       # "supported" | "unsupported"
    fmt: str | None = None              # format name, or the reason when unsupported
    class_error: str | None = None
    storage_done: bool = False
    storage_warnings: list[str] = field(default_factory=list)
    drive_kind: str = ""                # "ssd" | "hdd" | "removable" | "network" | "ramdisk" | "unknown" (from storage.assess)
    cloud_provider: str | None = None
    special: str | None = None          # a file (or, for a folder, one of its files) stored compressed / sparse / EFS
    shred_refusal: str = ""             # shred.refusal_reason: "drive" | "user_folder" | "system_folder" | "program_folder" | ""


_SPECIAL_ORDER = ("encrypted", "compressed", "sparse")      # most serious first


def _worst(kinds: set) -> str | None:
    return next((k for k in _SPECIAL_ORDER if k in kinds), None)


def _count_items(root: Path) -> tuple[int, bool, str | None]:
    """(items below root, stopped at the cap, most serious compressed/sparse/EFS kind among the files seen)."""
    n, stack, kinds = 0, [str(root)], set()
    while stack:
        try:
            with os.scandir(stack.pop()) as it:
                for e in it:
                    n += 1
                    if n >= _COUNT_CAP:
                        return n, True, _worst(kinds)
                    try:
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                        else:       # attributes come with the directory listing: no extra disk access
                            k = shred.special_kind(getattr(e.stat(follow_symlinks=False), "st_file_attributes", 0))
                            if k:
                                kinds.add(k)
                    except OSError:
                        pass
        except OSError:
            pass
    return n, False, _worst(kinds)


def risk_lines(drive_kind: str, cloud_provider: str | None, special: str | None = None,
               in_folder: bool = False) -> list[str]:
    """One complete sentence per finding, in a fixed order. HDD and RAM disks give none."""
    out = []
    if special:
        out.append((RISK_SPECIAL_IN_FOLDER if in_folder else RISK_SPECIAL)[special])
    if drive_kind == "ssd":
        out.append(RISK_SSD)
    elif drive_kind == "removable":
        out.append(RISK_REMOVABLE)
    elif drive_kind == "network":
        out.append(RISK_NETWORK)
    if cloud_provider:
        out.append(RISK_CLOUD)
    if drive_kind == "unknown":
        out.append(RISK_UNKNOWN)
    return out


def risk_causes(lines) -> list[str]:
    """Each distinct cause named in a set of risk sentences, once, in order of first appearance."""
    return list(dict.fromkeys(RISK_CAUSE[ln] for ln in lines if ln in RISK_CAUSE))


def short_risk(note: str) -> list[str]:
    """The causes in a row note that holds nothing but risk sentences; [] for any other note."""
    rest, causes = note, []
    for line, cause in RISK_CAUSE.items():
        if line in rest:
            rest = rest.replace(line, ""); causes.append(cause)
    return [] if rest.strip() else list(dict.fromkeys(causes))


def confirm_item_lines(entries: list[tuple[str, str, list[str]]]) -> tuple[list[str], list[str]]:
    """(items, tips) for the confirmation list from (shown name, full path, risk sentences) per item.
    A sentence that applies to one item stays under it as a "\\t" sub-line. A sentence shared by several items is listed
    once, after the items, so a long list does not repeat it: "All 3 items: Warning: ..." when it covers every item,
    otherwise it names the items it covers ("In a.txt, c.txt: ...", "In a.txt, c.txt and 3 more: ...")."""
    count: dict[str, int] = {}
    who: dict[str, list[str]] = {}
    for name, _tip, lines in entries:
        for ln in dict.fromkeys(lines):
            count[ln] = count.get(ln, 0) + 1
            who.setdefault(ln, []).append(name)
    items, tips = [], []
    for name, tip, lines in entries:
        items.append(name); tips.append(tip)
        for ln in dict.fromkeys(lines):
            if count[ln] == 1:
                items.append("\t" + ln); tips.append("")
    for ln, k in count.items():
        if k > 1:
            if k == len(entries):
                lead = f"All {unit(k, 'item')}"
            elif k > 2:
                lead = f"In {', '.join(who[ln][:2])} and {k - 2} more"
            else:
                lead = f"In {', '.join(who[ln])}"
            items.append(f"\t{lead}: {ln}"); tips.append("")
    return items, tips


def probe(base: Facts, need_class: bool, need_storage: bool, need_count: bool, cache: dict | None = None) -> Facts:
    """Runs off the GUI thread. Never raises. Folders are never listed as rows, only counted."""
    f = replace(base, storage_warnings=list(base.storage_warnings))
    p = f.path
    try:
        st = os.stat(p)
    except OSError:
        f.probed, f.exists = True, False
        return f
    f.probed, f.exists = True, True
    f.shred_refusal = shred.refusal_reason(p) or ""
    f.is_dir = _stat.S_ISDIR(st.st_mode)
    f.is_age = (not f.is_dir) and p.suffix.lower() == ".age"
    f.size = None if f.is_dir else st.st_size
    f.placeholder = bool(getattr(st, "st_file_attributes", 0) & _OFFLINE_ATTRS)
    if not f.is_dir:
        f.special = shred.special_kind(getattr(st, "st_file_attributes", 0))
    if need_count and f.is_dir and not f.counted:
        f.count, f.count_capped, f.special = _count_items(p)
        f.counted = True
    if need_class and not f.classified:
        f.classified = True
        if not (f.is_dir or f.is_age or f.placeholder):
            try:
                f.fmt_status, f.fmt = runner.classify(p)
            except Exception as e:          # locked file, vanished, hostile header: never crash the list
                f.class_error = "access denied" if isinstance(e, PermissionError) else "file error"
    if need_storage and not f.storage_done:
        key = path_key(p.parent)
        hit = cache.get(key) if cache is not None else None
        if hit is None:
            try:
                info = storage.assess(p)
            except Exception:
                info = storage.StorageInfo(p)
            hit = (info.warnings(), info.drive_kind, info.cloud_provider)
            if cache is not None:
                cache[key] = hit
        f.storage_warnings, f.drive_kind, f.cloud_provider = list(hit[0]), hit[1], hit[2]
        f.storage_done = True
    return f


# ---------------------------------------------------------------- one row: status, note, will it run
@dataclass
class RowInfo:
    status: str
    note: str
    run: bool
    action: str = ""            # "clean" | "encrypt" | "decrypt" | "shred" | ""
    can_unclean: bool = False   # Clean page with "encrypt the cleaned copies": can be encrypted only without cleaning (explicit tick)


def tab_steps(tab: str, ticked: frozenset = frozenset()) -> frozenset:
    """The page's own step plus the extra steps its ticked options add (Clean: encrypt, shred; Encrypt: shred).
    The order is fixed elsewhere: clean -> encrypt -> trial decrypt -> shred."""
    return frozenset({tab}) | frozenset(ticked)


# ---------------------------------------------------------------- which options apply
# The ticked checkboxes (the 8 below) are only a request. An option counts ("live") only when it is shown AND enabled
# AND ticked; callers read option values from `live`, never from widget visibility.
OPTION_NAMES = ("shred_after", "keep_quality", "keep_orient", "chroma420", "keep_icc", "omit_parts", "keep_parts", "out")

FORMAT_OPTIONS = ("keep_quality", "keep_orient", "chroma420", "keep_icc", "omit_parts", "keep_parts")


@dataclass(frozen=True)
class OptionFacts:
    fmts: frozenset = frozenset()  # formats of the listed files that will be cleaned: a setting exists only for these
    key_mode: bool = False         # Encrypt page: recipient keys instead of a password
    key_ready: bool = False        # key mode and the user's key file is chosen and usable (plain or unlocked)
    has_copies: bool = False       # Encrypt page: some listed file is a cleaned copy handed over from Clean
    only_copies: bool = False      # every listed file is one


@dataclass(frozen=True)
class OptionView:
    shown: dict      # name -> bool; the 8 options plus the notes that belong to one (keep_quality_hint, ...)
    enabled: dict    # name -> bool; never True for an option that is not shown
    live: dict       # name -> bool; the 8 options only: shown and enabled and ticked


def option_view(tab: str, crypt_mode: str, ticks, facts: OptionFacts = OptionFacts()) -> OptionView:
    """Which options are shown, enabled and live for this page. `ticks` maps option name -> ticked (missing = False);
    crypt_mode is "encrypt" or "decrypt" (Encrypt page switch). An option that is not shown or not enabled is never live."""
    shown: dict = {}; enabled: dict = {}; live: dict = {}

    def put(name: str, is_shown: bool, is_enabled: bool = True) -> None:
        shown[name] = is_shown
        enabled[name] = is_shown and is_enabled
        live[name] = enabled[name] and bool(ticks.get(name))

    # the Clean page has no next-step box: encrypting is offered after the run, or in one pass from its menu
    # in key mode the trial decrypt needs the user's key file, so shredding waits for it
    put("shred_after", tab == "encrypt" and crypt_mode == "encrypt", not facts.key_mode or facts.key_ready)
    extra = {"shred"} if live["shred_after"] else set()
    st = tab_steps(tab, frozenset(extra))
    fmts = facts.fmts if "clean" in st else frozenset()
    holders = not fmts.isdisjoint(JPEG_HOLDERS)      # a JPEG or WebP, or a file that may hold one
    put("keep_icc", not fmts.isdisjoint(ICC_FMTS))
    put("omit_parts", not fmts.isdisjoint(PART_FMTS))
    put("keep_parts", not fmts.isdisjoint(PART_FMTS))
    put("keep_quality", holders)
    lossless = live["keep_quality"]          # the rotation tag matters only when the image data is kept
    put("keep_orient", lossless and "jpeg" in fmts)
    put("chroma420", not fmts.isdisjoint(set(JPEG_HOLDERS) - {"webp"}) and not lossless)  # re-encoding only
    put("out", bool(st & {"clean", "encrypt"}))
    for note, owner in (("keep_quality_hint", "keep_quality"), ("keep_quality_more", "keep_quality"),
                        ("keep_parts_hint", "keep_parts")):
        shown[note] = enabled[note] = live[owner]
    # saved again (lossy) is the default; ticking "keep the image data as it is" removes the reason for the warning
    shown["reencode_hint"] = enabled["reencode_hint"] = holders and not lossless
    shown["format_card"] = enabled["format_card"] = any(
        shown[n] for n in ("keep_icc", "omit_parts", "keep_quality", "keep_orient", "chroma420"))
    # "Also encrypt to my own key": Encrypt page, key mode, needs the key file. Not one of OPTION_NAMES: the Clean page never has it.
    own_shown = tab == "encrypt" and crypt_mode == "encrypt" and facts.key_mode
    shown["own_key"], enabled["own_key"] = own_shown, own_shown and facts.key_ready
    live["own_key"] = enabled["own_key"] and bool(ticks.get("own_key"))
    # Cleaned copies have a choice of their own; "shred_after" then covers only the other files. Not one of
    # OPTION_NAMES: only the Encrypt page ever has it.
    encrypting = tab == "encrypt" and crypt_mode == "encrypt"
    shown["shred_copies"] = encrypting and facts.has_copies
    enabled["shred_copies"] = shown["shred_copies"] and (not facts.key_mode or facts.key_ready)
    live["shred_copies"] = enabled["shred_copies"] and bool(ticks.get("shred_copies"))
    if encrypting and facts.only_copies:
        shown["shred_after"] = enabled["shred_after"] = live["shred_after"] = False
    # why a visible option is greyed out
    shown["shred_after_reason"] = enabled["shred_after_reason"] = any(
        shown[n] and not enabled[n] for n in ("shred_after", "shred_copies"))
    return OptionView(shown, enabled, live)


SHRED_AFTER_REASON = "Available when you encrypt."


def row_info(f: Facts, tab: str, ticked: frozenset = frozenset(), overlap: bool = False,
             mode: str = "auto") -> RowInfo:
    """mode (Encrypt page only): "encrypt" / "decrypt" from the page switch; "auto" decides by the .age extension."""
    steps = tab_steps(tab, ticked)
    extra = " Also inside a listed folder." if overlap else ""
    if not f.probed:
        return RowInfo("Checking...", "", False)
    if not f.exists:
        return RowInfo("Not found", "File or folder not found.", False)
    if "shred" in steps and f.shred_refusal:
        return RowInfo("Not supported", shred.REFUSAL_TEXT[f.shred_refusal] + extra, False)
    if tab == "encrypt":
        if mode == "decrypt" and not f.is_age:
            return RowInfo("Not supported", "Not an .age file.", False)
        if mode == "encrypt" and f.is_age:
            return RowInfo("Not supported", "Already encrypted.", False)
        if f.is_age:
            return RowInfo("Ready", extra.strip(), True, "decrypt")
        return RowInfo("Ready", extra.strip(), True, "encrypt")
    if tab == "shred":
        return RowInfo("Ready", (" ".join(risk_lines(f.drive_kind, f.cloud_provider, f.special, f.is_dir)) + extra).strip(), True, "shred")
    if f.is_age:
        return RowInfo("Not supported", "Already encrypted. Use Decrypt on the Encrypt page.", False)
    if f.is_dir:
        return RowInfo("Not supported", "Folders can't be cleaned yet.", False)
    if f.placeholder:
        return RowInfo("Not supported", "Online-only cloud file. Make it available offline first.", False)
    if not f.classified:
        return RowInfo("Checking...", "", False)
    if f.class_error:
        return RowInfo("Not readable", f"Can't be read ({f.class_error}).", False)
    if f.fmt_status != "supported":
        if "encrypt" in steps:
            return RowInfo("Can't be cleaned", "Metadata stays if encrypted.", False, can_unclean=True)
        note = "Not supported yet." if (f.fmt or "").startswith("This file type") else (f.fmt or "Not supported.")
        return RowInfo("Not supported", note, False)
    return RowInfo("Ready", "", True, "clean")


def overlapping(keys: list[str], dir_keys: set[str]) -> set[str]:
    """Keys of listed items that sit inside another listed folder."""
    out = set()
    for k in keys:
        for d in dir_keys:
            if k != d and k.startswith(d.rstrip("\\/") + os.sep):
                out.add(k)
                break
    return out


# ---------------------------------------------------------------- passphrase
@dataclass
class PwState:
    ok: bool
    reason: str | None
    match_text: str         # "" until the repeat field has text
    strength_text: str      # plain length line ("Length: 12 characters"); never a strength word; "" when nothing typed
    show_confirm: bool
    warning: str = ""       # shown in red with an icon; never blocks the button


def pw_state(pw: str, pw2: str, encrypting: bool, decrypting: bool = False) -> PwState:
    """The length/strength/match rules apply ONLY when something is being encrypted.
    A decrypt-only list needs just a non-empty passphrase (old files may use short ones)."""
    if not (encrypting or decrypting):
        return PwState(True, None, "", "", False)
    if not encrypting:
        return PwState(bool(pw), None if pw else "Enter a password.", "", "", False)
    stext = f"Length: {unit(len(pw), 'character')}" if pw else ""
    match = ""
    if pw2:
        match = "✓ Passwords match" if pw == pw2 else "✗ Passwords do not match"
    if not pw:
        reason = "Enter a password."
    elif not pw2:
        reason = "Repeat the password."
    elif pw != pw2:
        reason = ""     # a mismatch has no reason text of its own; the page repeats match_text beside the button
    else:
        reason = None
    warn = SHORT_PW_WARNING if 0 < len(pw) < MIN_PW else ""
    return PwState(reason is None, reason, match, stext, True, warn)


# ---------------------------------------------------------------- button label and reason
def primary_label(tab: str, ticked: frozenset, infos: list[RowInfo], n_shred: int | None = None,
                  crypt_mode: str = "encrypt") -> str:
    """n_shred: how many of the files to encrypt will also be shredded (None = all of them). crypt_mode: the Encrypt page switch."""
    steps = tab_steps(tab, ticked)
    n = len(infos)
    if tab == "clean":
        if "encrypt" in steps and n:
            words = ("Clean, encrypt and shred" if "shred" in steps else "Clean and encrypt")
            return f"{words} {unit(n, 'file')}" + ("..." if "shred" in steps else "")
        return "Clean metadata"      # the count is in the line beside the button (ready_line)
    if tab == "encrypt":
        e = sum(1 for i in infos if i.action == "encrypt")
        d = sum(1 for i in infos if i.action == "decrypt")
        if e and d:
            s = f"Encrypt {unit(e, 'item')} and decrypt {d}"
            return s if len(s) < 30 else f"Encrypt and decrypt {unit(e + d, 'item')}"
        if e and "shred" in steps and n_shred is not None and n_shred < e:
            return f"Encrypt {unit(e, 'item')} and shred {n_shred}..."
        if e and "shred" in steps:
            return f"Encrypt and shred {unit(e, 'item')}..."
        if e:
            return f"Encrypt {unit(e, 'item')}"
        if d:
            return f"Decrypt {unit(d, 'file')}"
        return "Decrypt" if crypt_mode == "decrypt" else "Encrypt"
    return f"Shred {unit(n, 'item')}..." if n else "Shred"


def disable_reason(tab: str, ticked: frozenset, n_rows: int, n_run: int, pw_reason: str | None,
                   running: bool = False, pending: bool = False, crypt_mode: str = "encrypt") -> str | None:
    """First failing condition only, in fixed order: running, input, steps, passphrase, match."""
    if running:
        return "Wait for the current run to finish."
    if n_rows == 0:
        return "Add files to clean." if tab == "clean" else "Add files or folders."
    if pending:
        return "Checking the added items..."
    steps = tab_steps(tab, ticked)
    if n_run == 0:
        if tab == "encrypt" and crypt_mode == "decrypt":
            return "Add .age files."
        if tab == "encrypt" and n_rows:       # files are listed but none can be encrypted: .age files in Encrypt mode
            return "No files to encrypt in the list."
        return "Add at least one file that can be cleaned." if "clean" in steps else "Add files or folders."
    return pw_reason


COPY_NOTE, UNCLEANED_NOTE = "Cleaned copy.", "Not cleaned. Metadata stays."


# ---------------------------------------------------------------- Clean page: count line, settings summary, next step
ICC_FMTS = ("jpeg", "png", "gif", "webp", "tiff")           # formats whose colour profile can be kept
OFFICE_FMTS = ("docx", "xlsx", "pptx", "odt", "ods", "odp")  # formats with a choice of what to remove, like PDF
PART_FMTS = ("docx", "xlsx", "pptx", "odt", "ods", "odp", "zip", "epub", "svg")   # containers that can hold a part that can't be cleaned
_SETTING_PHRASES = (("keep_quality", "image data kept as it is"), ("keep_orient", "rotation tag kept"),
                    ("keep_icc", "colour profile kept"), ("chroma420", "colour detail reduced"),
                    ("omit_parts", "uncleanable parts left out"), ("keep_parts", "uncleanable parts copied"))
_RISKY_SETTINGS = ("keep_quality", "omit_parts", "keep_parts")     # each has an inline Warning of its own
_ROW_SETTINGS = (("keep_quality", JPEG_HOLDERS, "Image data will be kept."),
                 ("keep_icc", ICC_FMTS, "Colour profile will be kept."),
                 ("omit_parts", PART_FMTS, "Parts that can't be cleaned will be left out."),
                 ("keep_parts", PART_FMTS, "Parts that can't be cleaned will be copied as they are."))


def ready_line(n_run: int, n_unclean: int, asks_first: bool) -> list[str]:
    """Whole sentences shown beside the Clean button; asks_first = a PDF or Office choice window will open."""
    out = [f"{unit(n_run, 'file')} ready to clean."]
    if n_unclean:
        out.append(f"{n_unclean} can't be cleaned.")
    if asks_first:
        out.append("PDF and Office files may ask what to remove first.")
    return out


def format_summary(live: dict) -> tuple[list[str], list[str]]:
    """(phrases for the settings that differ from the default, names of the settings that need a Warning)."""
    return ([text for name, text in _SETTING_PHRASES if live.get(name)],
            [name for name in _RISKY_SETTINGS if live.get(name)])


def row_setting_note(fmt: str | None, live: dict) -> list[str]:
    """What the changed settings will do to a file of this format."""
    return [text for name, fmts, text in _ROW_SETTINGS if live.get(name) and fmt in fmts]


def next_step(results: list[JobResult], steps: frozenset, unclean: list[Path]) -> tuple[list[tuple[Path, str]], list[Path]]:
    """(cleaned copies with their SHA-256, files that can't be cleaned) to offer for encryption after a run. Nothing after a run that
    already encrypted: its outputs are .age files. The copies are the paths actually written, which may be numbered; each travels with the hash from
    the same result, so the two cannot be mismatched."""
    if "encrypt" in steps:
        return [], []
    copies = [(r.created, r.created_sha256) for r in results if r.ok and r.created is not None and r.created_sha256]
    return (copies, list(unclean)) if copies else ([], [])


def out_dir_notes(info: storage.StorageInfo, plaintext: bool) -> list[str]:
    """Honest notes about WHERE results are written. Plaintext copies (cleaned files, decrypted output) can
    stay behind on SSDs, in cloud-sync folders and on network drives; encrypted output is less sensitive."""
    notes = []
    if info.cloud_provider:
        notes.append(f"The output folder is cloud-synced ({info.cloud_provider}): " + (
            "readable copies will be uploaded and old versions may stay online." if plaintext
            else "the encrypted files will be uploaded."))
    if info.drive_kind == "network":
        notes.append("The output folder is on a network drive: the server and its backups may keep copies.")
    elif plaintext and info.drive_kind == "ssd":
        notes.append("The output folder is on an SSD: readable copies you delete later cannot be reliably overwritten.")
    elif plaintext and info.drive_kind == "removable":
        notes.append("The output folder is on a removable drive: it may be lost or read by others.")
    elif info.drive_kind == "unknown":
        notes.append("Shiva could not tell what kind of drive the output folder is on.")
    return notes


def options_note(steps: frozenset) -> str:
    """The honest description of what the ticked options do (a trial decrypt exists only where encrypting).
    Shown under the file list on the Clean and Encrypt pages; steps = tab_steps(tab, ticked)."""
    parts = []
    if "encrypt" in steps and len(steps) > 1:
        if "shred" in steps:
            parts.append("Shredding starts only after a trial decrypt passes.")
        else:
            parts.append("Each result is encrypted and verified by trial decrypt.")
    if "clean" in steps:
        parts.append(CLEAN_LIMITS)
    if "shred" in steps:
        parts.append(SHRED_LINE + " " + TRAILER)
    return " ".join(parts)


def shred_dialog_text(clean: bool, encrypt: bool, n: int, omit_parts: bool = False,
                      shreds: str = "originals") -> tuple[str, str, str]:
    """(title, body, do-it button) for the destructive confirmation. Claims a trial decrypt only if one happens.
    Conditional one-sentence notes (NOTE_CONTENT, NOTE_ARCHIVE) are added by the caller as separate lines."""
    if not (clean or encrypt):
        return unit_title(SHRED_TITLE, n, "item"), SHRED_BODY, "Shred"
    if encrypt and shreds == "copies":
        title = "Shred 1 cleaned copy after encrypting?" if n == 1 else f"Shred {n} cleaned copies after encrypting?"
        return title, COPIES_BODY, "Shred cleaned copies"
    if encrypt and shreds == "both":
        return unit_title("Shred %1 after encrypting?", n, "item"), BOTH_BODY, "Shred"
    if encrypt:
        return unit_title("Shred %1 after encrypting?", n, "original"), PIPE_BODY, "Shred originals"
    body = ("After each cleaned copy is saved and checked against the original, the original is overwritten "
            "and deleted. The cleaned copy is not encrypted.")
    return unit_title("Shred %1 after cleaning?", n, "original"), body, "Shred originals"


ABOUT_TITLE = "About shredding"
# (kind, text): "h" heading, "p" paragraph, "b" bullet. Mechanism words (wear levelling, journal, shadow copies) are
# allowed on this help page only; the main window stays in plain words.
ABOUT_SHREDDING = [
    ("h", "What Shred does"),
    ("p", "Shred overwrites the contents of an item, then deletes it. Shiva keeps no copy."),
    ("h", "Why it can fail"),
    ("p", "Overwriting writes to the file's own place on the drive. Some storage keeps older data elsewhere."),
    ("b", "SSDs and USB sticks: wear levelling (spreading writes over the chip) can leave old data in place."),
    ("b", "File system journal: Windows can keep a log of recent changes, and very small files can live in the file index."),
    ("b", "Shadow copies and backups: restore points or backups can hold earlier versions of a file."),
    ("b", "Cloud folders and network drives: the provider or server can keep copies and old versions."),
    ("h", "What helps"),
    ("p", "Turn on full-disk encryption before you store sensitive files. Recovered data is then unreadable without the disk's key."),
    ("p", "Keep sensitive files in encrypted form (use the Encrypt page) instead of leaving readable copies."),
    ("p", "Before you give away or sell a drive, erase the whole drive with the maker's tool, or destroy it physically."),
    ("h", "What Shiva checks"),
    ("p", "Shiva checks the drive type and cloud folders and shows a Warning on items that are worse than usual."),
    ("p", "It can't see shadow copies or backups."),
    ("h", "What Shiva can't promise"),
    ("p", 'Shiva can\'t promise that deleted data stays unrecoverable. Results are labelled "best effort".'),
]


def unit_title(template: str, n: int, noun: str) -> str:
    return template.replace("%1", unit(n, noun))


def confirm_notes(clean: bool, omit_parts: bool) -> list[str]:
    """Conditional lines under the item list of a delete-the-originals confirmation."""
    out = []
    if clean:
        out.append(NOTE_CONTENT)
    if clean and omit_parts:
        out.append(NOTE_ARCHIVE)
    return out


# ---------------------------------------------------------------- results
# Status word -> icon shape (drawn in gui/widgets.py); the word itself stays in the cell.
STATUS_KIND = {"Done": "ok", "Processed": "ok", "Warning": "warning", "Can't be cleaned": "warning",
               "Failed": "error", "Not fully shredded": "error", "Not found": "error", "Not readable": "error",
               "Skipped": "skipped", "Not supported": "skipped", "Cancelled": "cancelled",
               "Checking...": "working", "Working...": "working", "Waiting": "pending", "Ready": "ready"}


ARCHIVE_PART_TIP = ("The file holds a part whose format can't be cleaned (named under Reason), so nothing was "
                    "written. Under \"Format settings\", choose \"When a part can't be cleaned\" to leave such "
                    "parts out of the copy or copy them as they are. Copied parts may still hold metadata.")


@dataclass
class ResultRow:
    status: str
    text: str
    size_text: str
    details: list[str]
    technical: list[str] = field(default_factory=list)   # shown only under "Show technical details"
    tip: str = ""                                        # tooltip of the Result cell ("Learn more")

    @property
    def status_cell(self) -> str:
        return self.status


def skipped_row(path: Path, info: RowInfo, size: int | None) -> ResultRow:
    status = "Not found" if info.status == "Not found" else "Skipped"      # the list's word stays when the item is gone
    return ResultRow(status, info.note or "Not supported.", human_size(size),
                     [f"File: {path}", f"Status: {info.status}", info.note])


RISK_ROW = "Old data of the original may stay on the drive."
RISK_ROW_ONLINE = "Copies may stay online."
RISK_ROW_SERVER = "The server may keep copies."


def risk_row_text(lines) -> str:
    """What may remain, named by cause: the drive, online copies, a server's copies. Each sentence once."""
    out = []
    for ln in lines:
        t = RISK_ROW_ONLINE if ln == RISK_CLOUD else RISK_ROW_SERVER if ln == RISK_NETWORK else RISK_ROW
        if t not in out:
            out.append(t)
    return " ".join(out) or RISK_ROW


# Failure rows by error_code (errors.py): what happened + the next step. "Original unchanged." is appended by the caller.
ISOLATION_WARNING = (
    "Warning: Windows can't isolate the file reader. A harmful file could read or change your files and use the network.")
ISOLATION_HELP = (
    "Shiva reads files in a separate program, the file reader. When it is isolated, Windows keeps it off the network, and on "
    "NTFS drives it can open only Shiva's program files and files that Windows opens to every app (for example most of "
    "Program Files and some of ProgramData). It can still see the screen, the names of recent files, and your user and "
    "computer name. Files on FAT or exFAT drives stay open to it.",
    "Isolation doesn't work when Shiva runs from source or its folder is on a FAT or exFAT drive, and may not work when you "
    "can't change that folder. If the folder is the cause, close Shiva and move its folder to a folder of your own on an NTFS"
    " drive.",
    "Ticking the box covers this run or this file only. It is not saved.")


FAIL_TEXT = {
    "disk_full": "Not enough free space for the output. Free some space or choose another output folder.",
    "age_failed": "The password doesn't match this file, or the file is damaged. Check the password and run again.",
    "age_failed_encrypt": "Shiva could not finish this item. Select the row for details.",
    "in_use": "Another program is using the file. Close that program and run again.",
    "permission": "Windows denied access to the file or the output folder. Check the permissions or choose another "
                  "output folder.",
    "path_too_long": "The output path is too long. Shorten the file name or choose an output folder with a shorter path.",
    "folder_path_too_long": "A path inside this folder is too long to restore later. Shorten the names inside the folder "
                            "and run again.",
    "restore_path_too_long": "A path inside this archive is too long for this output folder. Choose an output folder with "
                             "a shorter path.",
    "streams_unreadable": "Windows would not list this item's hidden data. Check the item's permissions and run again.",
    "hidden_streams": "This item has hidden data (NTFS data streams) that would not be encrypted, and shredding would "
                      "destroy it. Turn off shredding or remove the hidden data.",
    "volume_unsupported": "Shredding is not supported on this drive. Turn off shredding, or use a file on a "
                          "local NTFS, FAT or exFAT drive.",
    "changed_since_read": "The item changed while Shiva was working. Close any program that uses it and run again.",
    "not_isolated": "Windows couldn't isolate the file reader, so this file was not cleaned. Run again.",
    "not_contained": "Windows would not apply the safety limits to the encryption helper, so it was stopped before it "
                     "processed the file. Run again.",
    "changed_during_run": "The item changed while Shiva was working. Close any program that uses it and run again.",
    "verify_failed": "The trial decrypt did not match, so the encrypted copy was removed. Run again.",
    "changed_after_verify": "The output changed after it was verified. Delete it and run again.",
    "copy_unchecked": "The copy named in the details was written but could not be read back, so it was not checked. Delete it and run again.",
    "restore_incomplete": "The folder was decrypted but could not be renamed. The data is in the hidden folder named in "
                          "the details. Rename or move it.",
}


# Where the Shred page cannot offer the usual next step ("turn off shredding"): information only.
FAIL_TEXT_SHRED = {
    "volume_unsupported": "Shredding is not supported on this drive. Shiva shreds only files on local NTFS, FAT or "
                          "exFAT drives.",
}


def _add_cleanup_lines(rr: ResultRow, r: JobResult) -> None:
    """Temporary plaintext that could not be overwritten must show on the row, whatever else happened to the item."""
    if not (r.plaintext_left or r.plaintext_deleted or r.unrecognized):
        return
    if r.unrecognized:
        rr.text += (f" Shiva left alone an item in {Path(r.unrecognized[0]).parent} that is named like a leftover but is "
                    "not one it can recognise. Check it, and shred or delete it yourself if you do not need it.")
        rr.details += [f"Left alone: {p}" for p in r.unrecognized]
    if r.plaintext_left:
        rr.text += f" Readable temporary data may still be in {Path(r.plaintext_left[0]).parent}. Shred or delete it yourself."
        rr.details += [f"Still there: {p}" for p in r.plaintext_left]
    if r.plaintext_deleted:
        rr.text += " A temporary file with readable data was deleted without being overwritten."
        rr.details += [f"Deleted, not overwritten: {p}" for p in r.plaintext_deleted]
    if rr.status == "Done":
        rr.status = "Warning"


def _encrypt_head(r: JobResult) -> str:
    """"Encrypted and verified." for a password; the key wording (never "verified" without a key file check) for keys."""
    if r.key_mode and r.recipient_count:
        return key_model.encrypt_head(r.recipient_count, r.recipient_kinds, r.verified_with_key, r.post_quantum_confirmed)
    return "Encrypted and verified."


def _pq_unconfirmed(r: JobResult) -> bool:
    """A key-mode row whose keys are post-quantum but whose file age-inspect did not confirm: a Warning."""
    return bool(r.key_mode and r.recipient_count and key_model.pq_unconfirmed(r.recipient_kinds, r.post_quantum_confirmed))


def result_row(r: JobResult, tab: str, ticked: frozenset = frozenset(), size_before: int | None = None,
               size_after: int | None = None, uncleanable: bool = False, risk_lines=(), copy: bool = False) -> ResultRow:
    """One result row. Storage jargon (the per-file notes of a shred) and the engine's own reason line of a successful
    item go to `technical`; the row says only what may remain. A successful shred at a risky location is a Warning."""
    rr = _result_row(r, tab, ticked, size_before, size_after, uncleanable)
    tech = []
    if tab == "shred":
        tech += [x for x in rr.details if x.startswith("Note: ")]
    if rr.status in ("Done", "Warning") and r.ok:
        tech += [x for x in rr.details if x.startswith("Reason: ")]
    if "for details" not in rr.text:      # a row that sends the user to the details keeps the reason there
        tech += [x for x in rr.details if x.startswith("Reason: age: ") and x not in tech]
    rr.details = [x for x in rr.details if x not in tech]
    rr.technical = tech
    if tab == "shred" and r.ok and r.original_removed and risk_lines and rr.status == "Done":
        rr.status, rr.text = "Warning", "Shredded (best effort). " + risk_row_text(risk_lines)
    elif tab == "shred" and rr.status == "Done":
        rr.text = "Shredded (best effort)."
    elif tab != "shred" and r.ok and r.original_removed and risk_lines and rr.status == "Done":
        rr.status, rr.text = "Warning", rr.text + " " + risk_row_text(risk_lines)      # one event, one status (same rule as the Shred tab)
    _add_cleanup_lines(rr, r)     # last: it turns Done into Warning, which the risk rules above would then skip
    if copy:
        _say_copy(rr)
    return rr


# A handed-over cleaned copy is not the user's original: its row never calls it one.
_COPY_WORDS = (("Original shredded (best effort)", "Cleaned copy shredded (best effort)"),
               ("Original: not shredded", "Cleaned copy: not shredded"),
               ("Original kept", "Cleaned copy kept"), ("Original unchanged.", "Cleaned copy unchanged."),
               ("The original may be partly overwritten.", "The cleaned copy may be partly overwritten."),
               ("Old data of the original may stay on the drive.", "Old data of the cleaned copy may stay on the drive."),
               # the engine's own reason line (technical details)
               ("original overwritten and removed", "cleaned copy overwritten and removed"),
               ("the original was NOT", "the cleaned copy was NOT"),
               ("the original could not be", "the cleaned copy could not be"))


def _say_copy(rr: ResultRow) -> None:
    def words(s: str) -> str:
        for old, new in _COPY_WORDS:
            s = s.replace(old, new)
        return s
    rr.text = words(rr.text)
    rr.details = [x if x.startswith(("File: ", "Output: ")) else words(x) for x in rr.details]
    rr.technical = [words(x) if x.startswith("Reason: ") else x for x in rr.technical]


def _result_row(r: JobResult, tab: str, ticked: frozenset = frozenset(), size_before: int | None = None,
                size_after: int | None = None, uncleanable: bool = False) -> ResultRow:
    steps = tab_steps(tab, ticked)
    shred_req = "shred" in steps or r.shred_attempted      # a single row can ask for it without the check box
    created = r.created.name if r.created else None
    saved = created
    if r.created is not None and r.created.parent != r.path.parent:
        saved = f"{created} in folder {r.created.parent}"      # results went to another folder: name it in full
    size_text = human_size(size_before)
    if size_after is not None and tab != "shred":
        size_text += f" -> {human_size(size_after)}"
    d = [f"File: {r.path}"]
    if created:
        d.append(f"Output: {r.created}")
    if r.removed:
        d.append("Removed: " + ", ".join(r.removed))
    changed = [c for c in r.changed if c not in r.removed]    # what cleaning did to the content itself
    if changed:
        d.append("Changed: " + ", ".join(changed))
    if r.kept:
        d.append("Not removed: " + ", ".join(r.kept))
    notes = list(dict.fromkeys(r.warnings))          # an identical caveat is listed once
    d += [f"Note: {w}" for w in notes]
    pq_line = key_model.pq_detail(r.recipient_kinds, r.post_quantum_confirmed) if r.ok and r.key_mode else None
    if pq_line:
        d.append(pq_line)
    if r.shred_attempted:
        how = "yes" if r.original_removed else "not completely"
        d.append("Original: not shredded" if r.original_untouched and not r.original_removed
                 else "Original shredded (best effort): " + how)
    reason = re.sub(r"^[A-Za-z_]+(?:Error|Exception|Unsupported): ", "", r.message)
    if notes:       # the engine's message may only repeat the notes: keep what is left of it
        left = reason
        for w in notes:
            left = left.replace(w, "")
        left = re.sub(r"\s+", " ", left).strip(" ;.")
        reason = left + "." if left else ""
    if reason:
        d.append("Reason: " + reason)
    where = r.path.parent

    if r.partially_shredded or r.error_kind == "partial_shred":
        return ResultRow("Not fully shredded", "Not fully shredded. Some items were already overwritten or "
                         f"deleted. Check what is left in {where}.", size_text, d)
    if r.cancelled or r.error_kind == "cancelled":
        if r.shred_attempted:
            return ResultRow("Not fully shredded", f"Cancelled while shredding. Check what is left in {where}.",
                             size_text, d)
        return ResultRow("Cancelled", "Cancelled. Original unchanged.", size_text, d)
    if not r.ok:
        if r.error_kind == "unsupported":
            if r.error_code == ARCHIVE_MEMBER:
                return ResultRow("Failed", "Failed. Contains a part that cannot be cleaned. Original unchanged. "
                                 "Learn more", size_text, d + [ARCHIVE_PART_TIP], tip=ARCHIVE_PART_TIP)
            if r.error_code in FAIL_TEXT:
                what = FAIL_TEXT_SHRED.get(r.error_code, FAIL_TEXT[r.error_code]) if tab == "shred" else FAIL_TEXT[r.error_code]
                tail = "Nothing was changed." if tab == "shred" else "Original unchanged."
                return ResultRow("Failed", f"Failed. {what} {tail}", size_text, d)
            return ResultRow("Failed", "Failed. Not supported. Original unchanged.", size_text, d)
        if r.error_code == OUTPUT_EXISTS and r.conflict is not None:
            # the engine never overwrites: say what is in the way and what to do (the Reason line repeats it in full)
            kind = "folder" if r.conflict.is_dir() else "file"
            untouched = "The .age file is unchanged." if r.path.suffix.lower() == ".age" else "Original unchanged."
            d = [x for x in d if not x.startswith("Reason: ")]
            d.append(f"Note: The output {kind} {r.conflict.name} already exists in {r.conflict.parent}.")
            return ResultRow("Failed", f"Failed. The output {kind} {r.conflict.name} already exists. "
                             f"Rename or move it, or choose another output folder. {untouched}", size_text, d)
        if r.error_code in key_model.KEY_FAIL_CODES and tab != "shred":
            decrypting = r.path.suffix.lower() == ".age"
            untouched = "The .age file is unchanged." if decrypting else "Original unchanged."
            return ResultRow("Failed", f"Failed. {key_model.key_fail_text(r.error_code, decrypting)} {untouched}",
                             size_text, d)
        if r.error_code in FAIL_TEXT and tab != "shred":
            untouched = "The .age file is unchanged." if r.path.suffix.lower() == ".age" else "Original unchanged."
            what = FAIL_TEXT[r.error_code]
            if r.error_code == "age_failed" and r.path.suffix.lower() != ".age":
                what = FAIL_TEXT["age_failed_encrypt"]
            return ResultRow("Failed", f"Failed. {what} {untouched}", size_text, d)
        if r.shred_attempted or r.original_removed or tab == "shred":
            return ResultRow("Failed", f"Failed. The original may be partly overwritten. Check what is left in {where}.",
                             size_text, d)
        return ResultRow("Failed", f"Failed. {FAIL_TEXT['age_failed_encrypt']} "
                         + ("The .age file is unchanged." if r.path.suffix.lower() == ".age" else "Original unchanged."),
                         size_text, d)

    warn =bool(r.kept) or uncleanable
    tail = ""
    if tab == "shred":
        if r.original_removed:
            text = "Shredded (best effort). See details for limits at this location."
        else:
            text, warn = "Part of the original may remain. See details.", True
        return ResultRow("Warning" if warn else "Done", text, size_text, d)
    if tab == "encrypt" and r.path.suffix.lower() == ".age":
        text = (f"Decrypted with your key file to {saved}. The .age file is kept." if r.key_mode
                else f"Decrypted to {saved}. The .age file is kept.")
    elif tab == "encrypt" and not shred_req:
        text, warn = f"{_encrypt_head(r)} Saved as {saved}. Original kept.", warn or _pq_unconfirmed(r)
    elif tab == "clean" and "encrypt" not in steps:
        text = unchanged_text(r, False) if r.unchanged else f"Saved as {saved}. Original kept."
    else:       # the pipeline: clean (optional) -> encrypt -> trial decrypt -> shred (optional)
        if "clean" in steps:
            head = "Encrypted without cleaning (its metadata stays)." if uncleanable else "Cleaned, encrypted and verified."
            if r.unchanged:
                head = unchanged_text(r, True)
            if r.key_mode and r.recipient_count and not uncleanable:      # keys: say only what was checked
                head = (head.replace("Encrypted and verified.", _encrypt_head(r)) if r.unchanged
                        else "Cleaned. " + _encrypt_head(r))
                warn = warn or _pq_unconfirmed(r)
        else:
            head, warn = _encrypt_head(r), warn or _pq_unconfirmed(r)
        if r.original_removed:
            tail = " Original shredded (best effort)."
        elif r.shred_attempted and r.original_untouched:
            tail, warn = " Original kept (not shredded; see details).", True
            if r.shred_differs:
                tail = " Original kept: it changed after cleaning. Shred it on the Shred page if you want it gone."
        elif r.shred_attempted:
            tail, warn = " The original may be partly overwritten. Check it before use. See details.", True
        elif shred_req:
            tail, warn = " Original kept (not shredded; see details).", True
        else:
            tail = " Original kept."
        text = f"{head} Saved as {saved}.{tail}"
    if r.renamed:
        text += " " + (f"{r.usual.name} already exists and was not overwritten. A number was added to the new name."
                       if r.usual is not None else "That name already exists, so a number was added.")
    if r.kept:
        text = "Not removed: " + ", ".join(r.kept) + ". " + text
    if not shred_req and not r.kept and r.warnings:
        specific, standing = split_warnings(r.warnings)
        if specific:        # about this file (possible covered content, rotation tag removed, unparsed page ...)
            text, warn = text + " See details.", True
        elif standing:      # the format's known limits, the same for every file of that kind
            text += " Limits apply: see details."
    return ResultRow("Warning" if warn else "Done", text, size_text, d)


def unchanged_text(r: JobResult, encrypted: bool) -> str:
    """The lead of a row whose cleaned bytes equal the original's. It states only what was found, never that the file
    is clean: parts that cannot be cleaned (or kept on purpose) may still be in it."""
    from .steps import KEPT_UNCLEAN
    if KEPT_UNCLEAN in r.kept:
        return "Cleaning would not change the file. Encrypted and verified." if encrypted else \
            "No copy was saved because cleaning would not change the file. Original unchanged."
    nothing = "Nothing else to remove." if r.kept else "Nothing to remove."
    return f"{nothing} Encrypted and verified." if encrypted else f"{nothing} No copy was saved. Original unchanged."


def split_warnings(warnings) -> tuple[list[str], list[str]]:
    """(specific to this file, standing limits)."""
    from .metadata import pdf
    limits = {pdf.IMAGES_WARNING, pdf.NOT_CLEANED_WARNING}
    specific = [w for w in warnings if w not in limits]
    return specific, [w for w in warnings if w in limits]


def summary_text(statuses: list[str], tab: str = "") -> str:
    """Counts per status. On the Shred tab a finished item is "shredded (best effort)", never a bare "done"."""
    order = [("Done", "shredded (best effort)" if tab == "shred" else "done"), ("Warning", "warnings"), ("Not fully shredded", "not fully shredded"),
             ("Failed", "failed"), ("Not found", "not found"), ("Skipped", "skipped"), ("Cancelled", "cancelled")]
    parts = [f"{statuses.count(k)} {'warning' if k == 'Warning' and statuses.count(k) == 1 else w}"
             for k, w in order if statuses.count(k)]
    return ", ".join(parts) + "." if parts else "Nothing was processed."


RISK_SUMMARY = "Traces of shredded items may remain: %1."    # %1 = the distinct causes (risk_causes), each named once


def summary_level(statuses: list[str], location_risk: bool = False, neutral_skips: bool = False) -> str:
    """Worst severity of a run: "error" | "warning" | "success". A shred where every item succeeded but some sit on a
    drive or folder that may keep copies is still a warning (the green banner would read like a guarantee).
    A "Skipped" item was listed but left as it was (metadata still in it, still on the drive, not encrypted), so it
    keeps the banner a warning. Only a file that belongs to the other Encrypt/Decrypt mode needed nothing: the caller
    says so with neutral_skips."""
    if any(s in ("Failed", "Not fully shredded") for s in statuses):
        return "error"
    skipped_matters = "Skipped" in statuses and not neutral_skips
    if location_risk or skipped_matters or any(s in ("Warning", "Not found", "Cancelled") for s in statuses):
        return "warning"
    return "success"


def first_problem_index(statuses: list[str]) -> int:
    """Row to select after a run: the first one that is not Done (or 0 when everything is Done)."""
    for i, s in enumerate(statuses):
        if s != "Done":
            return i
    return 0


def finish_text(statuses: list[str], n_run: int) -> str:
    """Status line after a run. The results banner carries the counts, so this says only what it does not (empty
    otherwise). 'Nothing was changed' only if nothing actually ran."""
    cancelled = statuses.count("Cancelled")
    if cancelled and cancelled == len(statuses):
        return "Cancelled. Nothing was changed."
    if cancelled:       # the banner counts what each item ended as, so a cancel cannot hide a Failed or half-shredded row
        s = "Originals of cancelled items are unchanged."
        return s + (" Check the items marked Not fully shredded." if "Not fully shredded" in statuses else "")
    if "Not fully shredded" in statuses:
        return "Check the items marked Not fully shredded."
    return ""


# ---------------------------------------------------------------- stage list (display only)
# The list is shown for a run with two or more steps. While running it names the planned stages and nothing else: no
# progress is claimed. After the run it shows what was recorded. It never decides a row status or the banner: the
# shred word comes from the row's own result flags, not from the recorder.
STAGE_LABEL = {stages.CLEAN: "Clean metadata", stages.ENCRYPT: "Encrypt", stages.VERIFY: "Verify by trial decrypt",
               stages.SHRED: "Shred original"}
_BEGAN = (stages.DONE, stages.FAILED, stages.CANCELLED, stages.ATTEMPTED)


@dataclass(frozen=True)
class StageLine:
    label: str
    word: str = ""          # empty while running
    kind: str = ""          # status icon kind, empty = no icon


def _stage_label(name: str, copy: bool) -> str | None:
    return "Shred cleaned copy" if copy and name == stages.SHRED else STAGE_LABEL.get(name)


def planned_stage_lines(path, opts, steps: frozenset, copy: bool = False, verify: bool = True) -> list[StageLine]:
    """Planned stages of one item for the running state: names only. Empty unless two or more steps are ticked."""
    if len(steps) < 2:
        return []
    names = [n for n in stages.planned(path, opts) if verify or n != stages.VERIFY]
    return [StageLine(_stage_label(n, copy)) for n in names] if len(names) >= 2 else []


def shred_stage_word(r: JobResult, risky: bool = False, copy: bool = False) -> tuple[str, str]:
    """(word, icon kind) of an attempted shred stage. The word comes from the row flags only; `risky` (the same
    risk lines the result row uses) only turns the icon of a removed original into a warning."""
    if not r.ok and r.error_kind == "unsupported":
        return "Not shredded", "warning"
    if r.original_removed:
        return "Shredded (best effort)", "warning" if risky else "ok"
    if r.original_untouched:
        return "Not shredded, cleaned copy kept" if copy else "Not shredded, original kept", "warning"
    return "Not fully shredded", "error"


def recorded_stage_lines(r: JobResult | None, steps: frozenset, risky: bool = False,
                         copy: bool = False) -> list[StageLine]:
    """Recorded stages of one finished item. Empty (list hidden) for fewer than two steps, a missing result, fewer
    than two recorded stages, or when no stage began."""
    if r is None or len(steps) < 2 or len(r.stages) < 2 or not any(s in _BEGAN for _n, s in r.stages):
        return []
    out = []
    for name, state in r.stages:
        label = _stage_label(name, copy)
        if label is None:
            return []
        if state == stages.NOT_STARTED or (state == stages.SKIPPED and not r.ok):
            word, kind = "Not started", "pending"
        elif state == stages.SKIPPED:
            word, kind = "Skipped", "skipped"
        elif name == stages.SHRED:
            word, kind = shred_stage_word(r, risky, copy)
        elif state == stages.DONE:
            word, kind = ("Done, some metadata not removed", "warning") if name == stages.CLEAN and r.kept else ("Done", "ok")
        elif state == stages.CANCELLED:
            word, kind = "Cancelled", "cancelled"
        else:
            word, kind = "Failed", "error"
        out.append(StageLine(label, word, kind))
    return out
