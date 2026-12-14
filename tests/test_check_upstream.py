"""tools/check_upstream.py: which host gets the token, and how advisories are reported (no network)."""
from __future__ import annotations

import importlib.util
import io
from pathlib import Path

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
