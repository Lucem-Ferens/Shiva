"""tools/check_upstream.py: which host gets the token, and how advisories are reported (no network)."""
from __future__ import annotations

import http.client
import importlib.util
import io
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location("shiva_upstream_tool", ROOT / "tools" / "check_upstream.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


upstream = _load()


def test_the_github_token_is_sent_to_the_github_api_only(monkeypatch):
    sent = {}

    def fake_urlopen(req, timeout):
        sent[req.full_url] = req.get_header("Authorization")
        return io.BytesIO(b"{}")

    monkeypatch.setenv("GITHUB_TOKEN", "token-for-test")
    monkeypatch.setattr(upstream.urllib.request, "urlopen", fake_urlopen)
    upstream._get("https://api.github.com/repos/a/b/releases/latest")
    upstream._get("https://pypi.org/pypi/nuitka/json")
    assert sent == {"https://api.github.com/repos/a/b/releases/latest": "Bearer token-for-test",
                    "https://pypi.org/pypi/nuitka/json": None}


def test_advisory_targets_are_the_locked_packages_and_age():
    targets = upstream.advisory_targets({"age": {"version": "9.9.9"}})
    names = [name for _eco, name, _version in targets]
    assert {"pikepdf", "pillow", "lxml", "pypdfium2"} <= {n.lower() for n in names}
    assert targets[-1] == ("Go", "filippo.io/age", "9.9.9")
    assert all(version[0].isdigit() and " " not in version for _eco, _name, version in targets)


def test_only_the_listed_packages_are_reported(monkeypatch):
    answer = b'{"results": [{}, {"vulns": [{"id": "GHSA-test"}]}]}'
    monkeypatch.setattr(upstream.urllib.request, "urlopen", lambda req, timeout: io.BytesIO(answer))
    found = upstream.advisories([("PyPI", "a", "1.0"), ("PyPI", "b", "2.0")])
    assert found == [{"name": "b", "kind": "advisory", "ours": "2.0", "advisories": ["GHSA-test"]}]


def test_a_short_answer_is_an_error_not_a_clean_result(monkeypatch):
    monkeypatch.setattr(upstream.urllib.request, "urlopen", lambda req, timeout: io.BytesIO(b'{"results": [{}]}'))
    with pytest.raises(ValueError):
        upstream.advisories([("PyPI", "a", "1.0"), ("PyPI", "b", "2.0")])


def test_the_token_does_not_follow_a_redirect(monkeypatch):
    requests = []

    def fake_urlopen(req, timeout):
        requests.append(req)
        return io.BytesIO(b"{}")

    monkeypatch.setenv("GITHUB_TOKEN", "token-for-test")
    monkeypatch.setattr(upstream.urllib.request, "urlopen", fake_urlopen)
    upstream._get("https://api.github.com/repos/a/b/releases/latest")
    moved = upstream.urllib.request.HTTPRedirectHandler().redirect_request(
        requests[0], None, 302, "Found", {}, "https://example.org/elsewhere")
    assert moved.get_header("Authorization") is None


def test_every_pinned_line_of_the_lock_is_checked():
    lock = (ROOT / "requirements" / "lock.txt").read_text(encoding="utf-8")
    pinned = [line for line in lock.splitlines() if re.match(r"[A-Za-z0-9]", line) and "==" in line]
    targets = upstream.advisory_targets({"age": {"version": "1.0"}})
    assert len([t for t in targets if t[0] == "PyPI"]) == len(pinned)


def test_an_unread_page_of_advisories_is_an_error(monkeypatch):
    answer = b'{"results": [{"next_page_token": "abc"}]}'
    monkeypatch.setattr(upstream.urllib.request, "urlopen", lambda req, timeout: io.BytesIO(answer))
    with pytest.raises(ValueError):
        upstream.advisories([("PyPI", "a", "1.0")])


def _run(monkeypatch, capsys, lookup) -> tuple[int, str]:
    def release(url):
        return {"info": {"version": "0"}, "urls": [], "tag_name": "v0"}

    monkeypatch.setattr(upstream, "_get", release)
    monkeypatch.setattr(upstream, "advisories", lookup)
    monkeypatch.setattr(upstream.sys, "argv", ["check_upstream.py"])
    return upstream.main(), capsys.readouterr().out


@pytest.mark.parametrize("failure", [OSError("down"), http.client.IncompleteRead(b""), TypeError("null answer")])
def test_a_failed_advisory_lookup_is_exit_2_and_never_clean(monkeypatch, capsys, failure):
    def lookup(targets):
        raise failure

    code, out = _run(monkeypatch, capsys, lookup)
    assert code == 2
    assert "OSV" in out and "lists no advisory" not in out


def test_a_listed_advisory_is_printed_and_exits_10(monkeypatch, capsys):
    code, out = _run(monkeypatch, capsys,
                     lambda targets: [{"name": "a", "kind": "advisory", "ours": "1.0", "advisories": ["GHSA-test"]}])
    assert code == 10
    assert "https://osv.dev/vulnerability/GHSA-test" in out
