"""Stage list words: planned names while running, recorded words after the run (Qt-free)."""
from pathlib import Path

from shiva import stages as st
from shiva import ui_model as m
from shiva.jobs import JobResult
from shiva.steps import StepOptions

TWO = frozenset({"clean", "encrypt"})
FULL = (("clean", "done"), ("encrypt", "done"), ("verify", "done"))


def _r(stages=FULL, **kw):
    kw.setdefault("ok", True)
    return JobResult(Path("a.txt"), message="", stages=tuple(stages), **kw)


def _words(r, steps=TWO):
    return [(x.label, x.word, x.kind) for x in m.recorded_stage_lines(r, steps)]


# ---- running
def test_planned_names_only_with_two_or_more_steps():
    o = StepOptions(clean=True, encrypt=True)
    lines = m.planned_stage_lines(Path("a.jpg"), o, TWO)
    assert [x.label for x in lines] == ["Clean metadata", "Encrypt", "Verify by trial decrypt"]
    assert all(x.word == "" and x.kind == "" for x in lines)
    assert m.planned_stage_lines(Path("a.txt"), StepOptions(encrypt=True), frozenset({"encrypt"})) == []


def test_no_trial_decrypt_is_planned_without_a_key_file():
    lines = m.planned_stage_lines(Path("a.jpg"), StepOptions(clean=True, encrypt=True), TWO, verify=False)
    assert [x.label for x in lines] == ["Clean metadata", "Encrypt"]


def test_planned_hidden_for_decrypt():
    assert m.planned_stage_lines(Path("a.age"), StepOptions(decrypt_age=True), TWO) == []


# ---- after the run
def test_success_row_words():
    assert _words(_r()) == [("Clean metadata", "Done", "ok"), ("Encrypt", "Done", "ok"),
                            ("Verify by trial decrypt", "Done", "ok")]


def test_clean_with_kept_parts_is_a_warning_not_a_claim():
    assert _words(_r(kept=["XMP"]))[0] == ("Clean metadata", "Done, some metadata not removed", "warning")


def test_skipped_only_on_success_rows():
    stages = (("clean", "done"), ("encrypt", "done"), ("verify", "skipped"))
    assert _words(_r(stages))[-1] == ("Verify by trial decrypt", "Skipped", "skipped")
    failed = _r((("clean", "done"), ("encrypt", "failed"), ("verify", "skipped")), ok=False, error_kind="error")
    assert _words(failed) == [("Clean metadata", "Done", "ok"), ("Encrypt", "Failed", "error"),
                              ("Verify by trial decrypt", "Not started", "pending")]


def test_not_started_and_cancelled():
    r = _r((("clean", "done"), ("encrypt", "cancelled"), ("verify", "not_started")),
           ok=False, cancelled=True, error_kind="cancelled")
    assert [w for _l, w, _k in _words(r)] == ["Done", "Cancelled", "Not started"]


# ---- hidden
def test_hidden_cases():
    assert m.recorded_stage_lines(None, TWO) == []
    assert m.recorded_stage_lines(_r(), frozenset({"encrypt"})) == []             # one step ticked
    assert m.recorded_stage_lines(_r(()), TWO) == []                              # nothing recorded
    assert m.recorded_stage_lines(_r((("clean", "done"),)), TWO) == []            # one stage
    refused = _r((("clean", "skipped"), ("encrypt", "not_started"), ("verify", "not_started")), ok=False, error_kind="error")
    assert m.recorded_stage_lines(refused, TWO) == []                             # no stage began
    assert m.recorded_stage_lines(_r((("bogus", "done"), ("encrypt", "done"))), TWO) == []


def test_every_state_of_every_stage_has_a_word():
    for name in m.STAGE_LABEL:
        for state in (st.DONE, st.FAILED, st.CANCELLED, st.SKIPPED, st.NOT_STARTED):
            for ok in (True, False):
                r = _r(((name, state), ("encrypt" if name != "encrypt" else "clean", "done")), ok=ok,
                       error_kind=None if ok else "error")
                for line in m.recorded_stage_lines(r, TWO):
                    assert line.word and line.kind
