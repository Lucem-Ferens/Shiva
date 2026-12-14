"""Report newer releases of the projects in third_party/MANIFEST.toml and known advisories for what is used.

Usage: python tools/check_upstream.py [--json]
Exit code: 0 = up to date and no advisory listed, 10 = a newer release or a listed advisory, 2 = lookup error.
Read-only: never changes any file. Uses the GitHub API (set GITHUB_TOKEN to avoid rate limits).
Newer releases are reported only; a human decides whether to adopt them.
Advisories come from OSV (osv.dev) for every package pinned in requirements/lock.txt and for age. OSV matches package
names, so it does not cover the C/C++ libraries bundled inside wheels (qpdf, PDFium, Qt, image codecs).
"""
from __future__ import annotations

import http.client
import json
import os
import re
import sys
import tomllib
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _get(url: str):
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                               "User-Agent": "shiva-upstream-check"})
    tok = os.environ.get("GITHUB_TOKEN")
    if tok and url.startswith("https://api.github.com/"):   # never to another host
        req.add_unredirected_header("Authorization", f"Bearer {tok}")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def _vtuple(v: str):
    parts = []
    for p in v.lstrip("vV").split("."):
        digits = "".join(ch for ch in p if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


# a lookup that fails in any of these ways is reported, never treated as "nothing found"
LOOKUP_ERRORS = (OSError, KeyError, TypeError, ValueError, http.client.HTTPException)


def advisory_targets(manifest: dict) -> list[tuple[str, str, str]]:
    """(ecosystem, package, version): the locked Python packages and the bundled age."""
    lock = (ROOT / "requirements" / "lock.txt").read_text(encoding="utf-8")
    pins = re.findall(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?==([^\s;\\]+)", lock, re.M)
    return [("PyPI", name, version) for name, version in pins] + [("Go", "filippo.io/age", manifest["age"]["version"])]


def advisories(targets: list[tuple[str, str, str]]) -> list[dict]:
    """The targets OSV lists an advisory for. Only package names and versions are sent."""
    body = {"queries": [{"package": {"ecosystem": eco, "name": name}, "version": version} for eco, name, version in targets]}
    req = urllib.request.Request("https://api.osv.dev/v1/querybatch", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "User-Agent": "shiva-upstream-check"})
    with urllib.request.urlopen(req, timeout=60) as r:
        results = json.load(r)["results"]
    if len(results) != len(targets):
        raise ValueError(f"OSV answered {len(results)} of {len(targets)} queries")
    if any(res.get("next_page_token") for res in results):
        raise ValueError("OSV returned only part of the advisories")
    return [{"name": name, "kind": "advisory", "ours": version, "advisories": [v["id"] for v in res["vulns"]]}
            for (_eco, name, version), res in zip(targets, results) if res.get("vulns")]


def main() -> int:
    as_json = "--json" in sys.argv
    manifest = tomllib.loads((ROOT / "third_party" / "MANIFEST.toml").read_text(encoding="utf-8"))
    rows, newer, errors = [], False, False
    for name, c in manifest.items():
        if "repo" not in c and "pypi" not in c:
            continue
        row = {"name": name, "kind": c["kind"], "ours": c["version"], "last_reviewed": c.get("last_reviewed")}
        try:
            if "pypi" in c:
                info = _get(f"https://pypi.org/pypi/{c['pypi']}/json")
                row["latest"] = info["info"]["version"]
                row["published"] = (info["urls"] or [{}])[0].get("upload_time_iso_8601")
                row["url"] = f"https://pypi.org/project/{c['pypi']}/{row['latest']}/"
            else:
                rel = _get(f"https://api.github.com/repos/{c['repo']}/releases/latest")
                row["latest"] = rel["tag_name"].lstrip("vV")
                row["published"] = rel.get("published_at")
                row["url"] = rel.get("html_url")
            row["newer"] = _vtuple(row["latest"]) > _vtuple(c["version"])
            newer |= row["newer"]
        except LOOKUP_ERRORS as e:
            row["error"] = str(e)
            errors = True
        rows.append(row)
    targets = advisory_targets(manifest)
    try:
        found = advisories(targets)
    except LOOKUP_ERRORS as e:
        found, errors = [], True
        rows.append({"name": "OSV", "error": str(e)})
    if as_json:
        print(json.dumps(rows + found, indent=2))
    else:
        for r in rows:
            if "error" in r:
                print(f"{r['name']:<10} ERROR {r['error']}")
            else:
                flag = "NEWER " if r["newer"] else "ok    "
                print(f"{flag}{r['name']:<10} ours={r['ours']:<8} upstream={r['latest']:<8} "
                      f"[{r['kind']}] published={r['published']} {r['url']}")
        for r in found:
            links = " ".join(f"https://osv.dev/vulnerability/{i}" for i in r["advisories"])
            print(f"VULN  {r['name']:<10} ours={r['ours']:<8} {links}")
        if not found and not any(r["name"] == "OSV" for r in rows):
            print(f"ok    OSV lists no advisory for the {len(targets)} packages checked")
    return 2 if errors else (10 if newer or found else 0)


if __name__ == "__main__":
    sys.exit(main())
