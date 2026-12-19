"""Shared contract and settings for the malformed-input tests (`tests/test_fuzz_*.py`)."""
from __future__ import annotations

from pathlib import Path

from hypothesis import HealthCheck, settings

from shiva.metadata import CleanError, CleanOutcome, dispatch

CORPUS = Path(__file__).parent / "fuzz_corpus"

# Fixed seed per run so that CI is repeatable; a failing input is printed and goes into the corpus by hand.
# The deadline stands in for "no hang": the worker's own limits are tested elsewhere.
FUZZ = settings(max_examples=150, deadline=5000, derandomize=True, database=None,
                suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large])


def corpus_files(fmt: str) -> list[Path]:
    return sorted(CORPUS.glob(f"{fmt}-*")) if CORPUS.is_dir() else []


def assert_contract(fmt: str, data: bytes, options: dict | None = None) -> None:
    """The bytes end in a CleanOutcome (clean_and_check has already verified it) or in CleanError / Unsupported.

    Any other exception escapes and fails the test; so does detect() disagreeing about what a clean result is."""
    try:
        out = dispatch.clean_and_check(fmt, data, options or {})
    except CleanError:
        return
    assert isinstance(out, CleanOutcome) and isinstance(out.data, bytes)
    # the cleaned bytes must still be recognised as the same kind of file
    assert dispatch.detect(out.data) == fmt
