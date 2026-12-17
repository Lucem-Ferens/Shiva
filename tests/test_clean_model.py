"""Qt-free rules of the Clean page: count line, settings summary, row notes, what is offered after a run."""
from pathlib import Path

from shiva import ui_model as m
from shiva.jobs import JobResult


def test_ready_line():
    assert m.ready_line(1, 0, False) == ["1 file ready to clean."]
    assert m.ready_line(3, 2, True) == ["3 files ready to clean.", "2 can't be cleaned.",
                                        "PDF and Office files may ask what to remove first."]


def test_format_summary_defaults_and_changes():
    assert m.format_summary({}) == ([], [])
    changed, warn = m.format_summary({"keep_icc": True, "omit_parts": True, "keep_quality": True})
    assert changed == ["image data kept as it is", "colour profile kept", "uncleanable parts left out"]
    assert warn == ["keep_quality", "omit_parts"]


def test_row_setting_note_only_for_affected_formats():
    live = {"keep_quality": True, "keep_icc": True, "keep_parts": True}
    assert m.row_setting_note("png", live) == ["Colour profile will be kept."]
    assert m.row_setting_note("docx", live) == ["Image data will be kept.",
                                                "Parts that can't be cleaned will be copied as they are."]
    assert m.row_setting_note("pdf", live) == []
    assert m.row_setting_note("jpeg", {}) == []


def test_next_step_offers_written_paths_only_after_a_plain_clean():
    done = JobResult(Path("a.jpg"), True, "ok", created=Path("a.cleaned (2).jpg"), created_sha256="ab")
    nothing = JobResult(Path("b.jpg"), True, "ok")
    failed = JobResult(Path("c.jpg"), False, "no")
    skipped = [Path("d.bin")]
    results = [done, nothing, failed]
    assert m.next_step(results, frozenset({"clean"}), skipped) == ([(Path("a.cleaned (2).jpg"), "ab")], skipped)
    assert m.next_step(results, frozenset({"clean", "encrypt"}), skipped) == ([], [])
    assert m.next_step([nothing, failed], frozenset({"clean"}), skipped) == ([], [])
