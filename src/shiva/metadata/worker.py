"""Worker subprocess: parses untrusted files away from the process that holds the passphrase.

The worker first writes READY; the window sends nothing before that.
Protocol (binary, stdin -> stdout): 4-byte big-endian header length, JSON header, then raw payload bytes.
Request header: {"op": "clean"|"scan"|"inspect"|"unhide", "format": str, "options": dict}. Response header:
{"ok": bool, "error": str|None, "kind": "error"|"unsupported"|None, "removed": [...], "kept": [...],
 "content_changed": [...], "warnings": [...], "categories": [...]} followed by the cleaned bytes (clean only).
"inspect" (PDF only) answers {"ok": bool, "inspection": dict} with the result of pdf_hidden.inspect_pdf.
"unhide" (PDF only, option "faint") answers {"ok": bool, "copy": dict} and the new file, see pdf_unhide.remove_hidden."""
from __future__ import annotations

import json
import struct
import sys

from . import HELPER_CODES, PDF_FORM, PDF_RESTRICTED, PDF_SIGNED, CleanError, Unsupported, dispatch


def _frame(header: dict, payload: bytes = b"") -> bytes:
    h = json.dumps(header).encode("utf-8")
    return struct.pack(">I", len(h)) + h + payload


MAX_HEADER = 16 * 1024 * 1024       # a header larger than this is not an answer of ours
MAX_TEXT = 2000                      # longest string kept from a helper answer
MAX_ITEMS = 500                      # most list items kept from a helper answer


READY = b"SHIVA-READY\n"


def parse_frame(buf: bytes) -> tuple[dict, bytes]:
    if len(buf) < 4:
        raise ValueError("short frame")
    (n,) = struct.unpack(">I", buf[:4])
    if n > MAX_HEADER or 4 + n > len(buf):
        raise ValueError("bad header length")
    header = json.loads(buf[4:4 + n].decode("utf-8"))
    if not isinstance(header, dict):
        raise ValueError("header is not an object")
    return header, buf[4 + n:]


def _text(v, limit: int = MAX_TEXT) -> str:
    return v[:limit] if isinstance(v, str) else ""


def _texts(v) -> list[str]:
    return [_text(x) for x in v[:MAX_ITEMS] if isinstance(x, str)] if isinstance(v, list) else []


def sanitize_response(h: dict) -> dict:
    """What the window keeps of a helper answer: only the fields it uses, with the types it expects, and bounded sizes.
    The helper parses untrusted files, so its answer is untrusted too."""
    kind = h.get("kind") if h.get("kind") in ("error", "unsupported") else None
    out = {"ok": h.get("ok") is True, "kind": kind}
    if _text(h.get("error")):                      # an empty message is left out, so callers use their own default
        out["error"] = _text(h.get("error"))
    if isinstance(h.get("code"), str) and h["code"] in HELPER_CODES:
        out["code"] = h["code"]
    for key in ("removed", "kept", "content_changed", "warnings", "kept_unclean"):
        out[key] = _texts(h.get(key))
    cats = []
    raw = h.get("categories")
    for c in (raw if isinstance(raw, list) else [])[:MAX_ITEMS]:
        if isinstance(c, dict):
            cat = {str(k)[:64]: (_text(v) if isinstance(v, str) else v) for k, v in c.items()
                   if isinstance(v, (str, bool, int, float)) or v is None}
            if all(isinstance(cat.get(k), str) for k in ("key", "label", "detail")) and isinstance(cat.get("content_changing"), bool):
                cats.append(cat)                  # the category window needs these four; anything else is not a category
    out["categories"] = cats
    if "inspection" in h:
        out["inspection"] = sanitize_inspection(h["inspection"])
    size = h.get("size")
    if isinstance(size, list) and len(size) == 2 and all(type(n) is int and n > 0 for n in size):
        out["size"] = size
    if "copy" in h:
        out["copy"] = sanitize_copy(h["copy"])
    return out


MAX_PICTURE = 4_000_000               # pixels of a page picture; the window reads no longer answer
MAX_SIDE = 10_000                     # and pixels of one side
MAX_FINDINGS = 5000                   # more than this is cut, and the answer says so
MAX_PAGE_TEXT = 50_000               # a whole page of text, for the text layer of a scan


def _number(v, low, high):
    return v if type(v) in (int, float) and low <= v <= high else None       # refuses NaN and bool


def sanitize_inspection(v) -> dict:
    """The same for the answer to "inspect". Anything dropped or cut sets "incomplete", so that a caller never shows
    "nothing found" for an answer it did not get in full."""
    v = v if isinstance(v, dict) else {}
    pages = v.get("pages") if type(v.get("pages")) is int and v["pages"] > 0 else 0
    out: dict = {"pages": pages, "incomplete": pages == 0}
    fields = {"found": ("reason", "text"), "faint": ("reason", "text"), "layers": ("text",), "different": ("read", "drawn"), "not_compared": ("what",)}
    for key, texts in fields.items():
        raw = v.get(key)
        out[key] = []
        if not isinstance(raw, list) or len(raw) > MAX_FINDINGS:
            out["incomplete"] = True
        for x in raw[:MAX_FINDINGS] if isinstance(raw, list) else []:
            page = _number(x.get("page"), 1, pages) if isinstance(x, dict) else None
            if page is None or not all(isinstance(x.get(t), str) for t in texts):
                out["incomplete"] = True
                continue
            item = {"page": int(page), **{t: _text(x[t], MAX_PAGE_TEXT) for t in texts}}
            out["incomplete"] |= any(len(x[t]) > MAX_PAGE_TEXT for t in texts)
            if key in ("found", "faint"):
                boxes = x.get("boxes") if isinstance(x.get("boxes"), list) else []
                item["boxes"] = kept = [b for b in boxes[:MAX_ITEMS] if isinstance(b, list) and len(b) == 4
                                 and all(_number(n, -1e6, 1e6) is not None for n in b)]
                out["incomplete"] |= not isinstance(x.get("boxes"), list) or len(kept) != len(boxes)
            out[key].append(item)
    redact = v.get("redact")
    out["redact"] = [n for n in redact[:MAX_FINDINGS] if type(n) is int and 1 <= n <= pages] if isinstance(redact, list) else []
    out["incomplete"] |= not isinstance(redact, list) or len(out["redact"]) != len(redact)
    out["no_copy"] = v.get("no_copy") if v.get("no_copy") in ("", PDF_RESTRICTED, PDF_SIGNED, PDF_FORM) else ""
    out["incomplete"] |= out["no_copy"] != v.get("no_copy")
    return out


def sanitize_copy(v) -> dict | None:
    """The same for the answer to "unhide". None when the answer is not complete: such a copy must not be used."""
    if not isinstance(v, dict) or v.get("outcome") not in ("checked", "partly checked"):
        return None
    pages, count = v.get("pages"), v.get("removed")
    if type(pages) is not int or pages < 1 or type(count) is not int or count < 0:
        return None
    lists: dict = {k: v.get(k) for k in ("pictures", "traces", "also_in", "not_searched")}
    if not all(isinstance(x, list) and len(x) <= MAX_FINDINGS for x in lists.values()):
        return None
    if not all(type(n) is int and 1 <= n <= pages for n in lists["pictures"] + lists["traces"]) or not all(isinstance(x, str) for x in lists["not_searched"]):
        return None
    if not all(isinstance(x, dict) and isinstance(x.get("text"), str) and isinstance(x.get("where"), str) for x in lists["also_in"]):
        return None
    rest = sanitize_inspection({"found": [], "layers": [], "no_copy": "", "different": v.get("replaced"), **{k: v.get(k) for k in ("pages", "faint", "redact", "not_compared")}})
    longer = any(len(x["text"]) >= 4 and x["where"] != "a bookmark title" for x in lists["also_in"])
    if rest["incomplete"] or v["outcome"] == "checked" and (rest["not_compared"] or lists["not_searched"] or longer):
        return None
    return {"outcome": v["outcome"], "removed": count, "pages": pages, "pictures": lists["pictures"], "traces": lists["traces"],
            "also_in": [{"text": _text(x["text"]), "where": _text(x["where"])} for x in lists["also_in"]],
            "not_searched": [_text(x) for x in lists["not_searched"]], "replaced": rest["different"],
            "faint": rest["faint"], "redact": rest["redact"], "not_compared": rest["not_compared"]}


def handle(buf: bytes) -> bytes:
    try:
        req, data = parse_frame(buf)
        fmt = req["format"]
        if req.get("op") == "scan":
            return _frame({"ok": True, "categories": dispatch.scan(dispatch.settle(fmt, data), data)})
        if req.get("op") == "inspect":
            if fmt != "pdf":
                raise Unsupported("Only PDF files can be checked for hidden text")
            from .pdf_hidden import inspect_pdf
            return _frame({"ok": True, "inspection": inspect_pdf(data)})
        if req.get("op") == "unhide":
            if fmt != "pdf":
                raise Unsupported("Hidden text can only be taken out of PDF files")
            from .pdf_unhide import remove_hidden
            new, report = remove_hidden(data, faint=(req.get("options") or {}).get("faint") is True)
            return _frame({"ok": True, "copy": report}, new)
        if req.get("op") == "page":
            if fmt != "pdf":
                raise Unsupported("Only pages of PDF files can be shown")
            from .pdf_view import draw_page
            w, h, raw = draw_page(data, req.get("page"))
            return _frame({"ok": True, "size": [w, h]}, raw)
        out = dispatch.clean_and_check(dispatch.settle(fmt, data), data, req.get("options") or {})
        return _frame({"ok": True, "removed": out.removed, "kept": out.kept, "content_changed": out.content_changed,
                       "warnings": out.warnings, "kept_unclean": out.kept_unclean}, out.data)
    except Unsupported as e:
        return _frame({"ok": False, "kind": "unsupported", "error": str(e), "code": e.code})
    except CleanError as e:
        return _frame({"ok": False, "kind": "error", "error": str(e), "code": e.code})
    except MemoryError:
        return _frame({"ok": False, "kind": "error", "error": "file too large to process safely"})
    except Exception as e:  # untrusted input: never let a parser bug look like success
        return _frame({"ok": False, "kind": "error", "error": f"internal error while reading the file ({type(e).__name__})"})


def main() -> int:
    sys.stdout.buffer.write(READY)          # the runtime is up; the window sends the file only after this
    sys.stdout.buffer.flush()
    buf = sys.stdin.buffer.read()
    sys.stdout.buffer.write(handle(buf))
    sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
