"""Files are read in isolation; without it only after the user has agreed, for that one run or file."""
import os
import threading
import time

import pytest
from PIL import Image

os.environ["QT_QPA_PLATFORM"] = "offscreen"
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from shiva import agecli, container, errors, sandbox, steps, ui_model  # noqa: E402
from shiva.gui import MainWindow  # noqa: E402
from shiva.metadata import CleanCancelled, CleanError, runner  # noqa: E402
from test_check_page import Engine, checked, until  # noqa: E402

QApplication.instance() or QApplication([])


def refuse(*_a, **_k):
    raise OSError("this drive keeps no access lists")


@pytest.fixture
def starts(monkeypatch):
    """True or False for every helper: started in the container or not."""
    seen: list = []
    real = sandbox.start

    class Box:
        @staticmethod
        def start(cmd, env, memory):
            seen.append(True)
            return real(cmd, env, memory)

    def plain(*a, **k):
        seen.append(False)
        return real(*a, **k)
    monkeypatch.setattr(container, "current", lambda: Box)
    monkeypatch.setattr(sandbox, "start", plain)
    return seen


@pytest.fixture
def blocked(monkeypatch):
    class Box:
        start = staticmethod(refuse)
    monkeypatch.setattr(container, "current", lambda: Box)


def files(folder):
    """One file of each kind that takes its own way to the helper."""
    from test_metadata_office import build, docx_parts
    import pikepdf
    a, b, d = folder / "a.jpg", folder / "b.pdf", folder / "c.docx"
    Image.new("RGB", (8, 8), (1, 2, 3)).save(a, "JPEG")
    doc = pikepdf.new(); doc.add_blank_page(); doc.save(b)
    d.write_bytes(build(docx_parts()))
    return [a, b, d]


# ---------------------------------------------------------------- the engine
@pytest.mark.parametrize("isolated", [True, False])
@pytest.mark.parametrize("encrypt", [True, False])
def test_every_helper_of_a_run_follows_the_choice(tmp_path, starts, isolated, encrypt):
    if encrypt and not (agecli.bin_dir() / "age.exe").is_file():
        pytest.skip("age binaries absent")
    got = steps.run_steps(files(tmp_path), "pw", steps.StepOptions(clean=True, encrypt=encrypt, isolated=isolated))
    assert all(r.ok for r in got), [r.message for r in got]
    assert len(starts) >= 4 and set(starts) == {isolated}       # the PDF is scanned first


def test_isolation_is_what_happens_when_nobody_says_anything(tmp_path, starts):
    from test_metadata_pdf_hidden import VISIBLE, make
    a, b, _d = files(tmp_path)
    pdf = make(VISIBLE)
    runner.clean_file(a); runner.scan_categories(b); runner.inspect_bytes(pdf); runner.page_picture(pdf, 1)
    try:
        runner.unhide_bytes(pdf)
    except CleanError:
        pass
    assert len(starts) == 5 and all(starts) and steps.StepOptions().isolated


def test_a_run_never_goes_on_by_itself(tmp_path, blocked, monkeypatch):
    monkeypatch.setattr(sandbox, "start", lambda *_a, **_k: pytest.fail("started without isolation"))
    before = files(tmp_path)
    for r in steps.run_steps(before, "", steps.StepOptions(clean=True, encrypt=False)):
        assert not r.ok and r.error_code == errors.NOT_ISOLATED in ui_model.FAIL_TEXT
    assert sorted(tmp_path.iterdir()) == sorted(before) and not runner.can_isolate()


def test_a_second_attempt_waits_for_the_other_helpers(monkeypatch):
    log: list = []

    class Box:
        @staticmethod
        def start(cmd, env, memory):
            log.append("start")
            if len(log) == 1:
                raise OSError("a file is locked")
            return sandbox.start(cmd, env, memory)
    monkeypatch.setattr(container, "current", lambda: Box)
    monkeypatch.setattr(container, "wait_idle", lambda seconds, cancel: log.append("wait"))
    assert runner.can_isolate() and log == ["start", "wait", "start"]


def test_cancel_during_the_wait(blocked, monkeypatch):
    stop = threading.Event()
    monkeypatch.setattr(container, "wait_idle", lambda seconds, cancel: cancel.set())
    with pytest.raises(CleanCancelled):
        runner.can_isolate(stop)


def test_a_helper_that_never_gets_ready_costs_seconds_not_minutes(monkeypatch):
    import subprocess
    import sys

    class Silent(subprocess.Popen):
        def close(self):
            self.kill(); self.wait()

    class Box:
        @staticmethod
        def start(cmd, env, memory):
            python = getattr(sys, "_base_executable", None) or sys.executable
            return Silent([python, "-c", "input()"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    monkeypatch.setattr(container, "current", lambda: Box)
    monkeypatch.setattr(runner, "START_S", 0.5)
    t = time.monotonic()
    with pytest.raises(CleanError) as e:
        runner.inspect_bytes(b"%PDF-")
    assert e.value.code == errors.NOT_ISOLATED and time.monotonic() - t < 15


# ---------------------------------------------------------------- the Clean page
@pytest.fixture
def w():
    win = MainWindow()
    win.resize(1000, 700); win.show(); QApplication.processEvents()
    yield win


@pytest.fixture
def clean(w, tmp_path, monkeypatch):
    """The Clean page with one file; can: what Windows says; ran: the options of each run."""
    page = w.pages["clean"]
    w.set_tab("clean")
    src = tmp_path / "a.jpg"
    Image.new("RGB", (8, 8), (1, 2, 3)).save(src, "JPEG")
    w.add_paths([src]); assert w.wait_for_probes()
    page.can, page.ran = False, []
    monkeypatch.setattr(runner, "can_isolate", lambda cancel=None: page.can)
    w.runStarted.connect(lambda opts, paths: page.ran.append(opts))
    return page


def finish(w):
    until(lambda: not w.busy)


def test_the_question_comes_before_the_run_and_counts_once(w, clean, tmp_path):
    q = clean.isolationQuestion
    assert q.isHidden()
    clean.primaryBtn.click(); finish(w)
    assert q.isVisible() and not q.box.isChecked() and "Warning" in q.warning.text() and not clean.ran
    clean.primaryBtn.click(); finish(w)                                 # no tick: asked again, nothing started
    assert q.isVisible() and not clean.ran and [p.name for p in tmp_path.iterdir()] == ["a.jpg"]
    q.box.setChecked(True)
    clean.primaryBtn.click(); until(lambda: clean.mode == "results")
    assert [o.isolated for o in clean.ran] == [False] and (tmp_path / "a.cleaned.jpg").exists()
    assert q.isHidden() and not q.box.isChecked()
    clean.primaryBtn.click()                                            # back to the list: the next run asks again
    w.add_paths([tmp_path / "a.jpg"]); assert w.wait_for_probes()
    clean.primaryBtn.click(); finish(w)
    assert q.isVisible() and not q.box.isChecked() and len(clean.ran) == 1


def test_a_tick_is_not_used_when_isolation_works_by_then(w, clean, starts):
    clean.primaryBtn.click(); finish(w)
    clean.isolationQuestion.box.setChecked(True)
    clean.can = True
    clean.primaryBtn.click(); until(lambda: clean.mode == "results")
    assert clean.ran[0].isolated and starts and all(starts) and clean.isolationQuestion.isHidden()


def test_clean_and_encrypt_asks_too_and_before_the_password(w, clean, monkeypatch):
    monkeypatch.setattr(w, "ask_clean_encrypt", lambda *_a: pytest.fail("asked for a password first"))
    clean.start_one_pass(); finish(w)
    assert clean.isolationQuestion.isVisible() and not clean.ran


def test_a_scan_that_is_not_isolated_asks_instead_of_going_on(w, clean, monkeypatch, tmp_path):
    clean.can = True
    w.add_paths([files(tmp_path)[1]]); assert w.wait_for_probes()

    def scan(p, cancel=None, *, isolated=True):
        raise CleanError("no", code=errors.NOT_ISOLATED)
    monkeypatch.setattr(runner, "scan_categories", scan)
    clean.primaryBtn.click(); finish(w)
    assert clean.isolationQuestion.isVisible() and not clean.ran


def test_a_tick_ends_with_a_run_that_does_not_start(w, clean, monkeypatch):
    clean.primaryBtn.click(); finish(w)
    clean.isolationQuestion.box.setChecked(True)
    monkeypatch.setattr(w, "ask_clean_encrypt", lambda *_a: None)       # the password window is cancelled
    clean.start_one_pass(); finish(w)
    assert not clean.ran and not clean.without_isolation()
    clean.primaryBtn.click(); finish(w)
    assert not clean.ran and clean.isolationQuestion.isVisible()


def test_a_tick_does_not_cover_files_added_later(w, clean, tmp_path):
    clean.primaryBtn.click(); finish(w)
    clean.isolationQuestion.box.setChecked(True)
    other = tmp_path / "b.jpg"; Image.new("RGB", (8, 8)).save(other, "JPEG")
    w.add_paths([other]); assert w.wait_for_probes()
    assert not clean.without_isolation()
    clean.primaryBtn.click(); finish(w)
    assert not clean.ran and clean.isolationQuestion.isVisible()


@pytest.mark.parametrize("one_pass", [False, True])
def test_closing_during_the_trial_start_starts_nothing(w, clean, monkeypatch, one_pass):
    monkeypatch.setattr(w, "ask_clean_encrypt", lambda *_a: pytest.fail("asked for a password"))

    def trial(cancel=None):
        until_closing = time.monotonic() + 5
        while not w._closing and time.monotonic() < until_closing:
            time.sleep(0.01)
        return True
    monkeypatch.setattr(runner, "can_isolate", trial)
    from PySide6.QtCore import QTimer
    QTimer.singleShot(50, w.close)
    clean.start_one_pass() if one_pass else clean.start()
    assert not clean.ran and not w.busy and not w.isVisible()


def test_a_tick_reaches_the_scan_of_a_pdf(w, clean, tmp_path, starts, monkeypatch):
    monkeypatch.setattr(w, "choose_pdf_categories", lambda name, cats, left: ([k["key"] for k in cats], False))
    w.add_paths([files(tmp_path)[1]]); assert w.wait_for_probes()
    clean.primaryBtn.click(); finish(w)
    clean.isolationQuestion.box.setChecked(True)
    clean.primaryBtn.click(); until(lambda: clean.mode == "results")
    assert len(starts) >= 3 and not any(starts)


def test_a_helper_that_was_isolated_and_then_failed_is_no_reason_to_ask(monkeypatch):
    def broken(*_a, **_k):
        raise CleanError("The cleaning helper stopped unexpectedly")
    monkeypatch.setattr(runner, "_call_worker", broken)
    assert runner.can_isolate()


def test_an_empty_list_has_no_question(w, clean):
    clean.primaryBtn.click(); finish(w)
    clean.isolationQuestion.box.setChecked(True)
    clean.clear_list()
    assert clean.isolationQuestion.isHidden() and not clean.without_isolation()


def test_pages_that_read_no_files_never_ask(w, tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "can_isolate", lambda *_a: pytest.fail("asked"))
    page = w.pages["encrypt"]; w.set_tab("encrypt")
    f = tmp_path / "n.txt"; f.write_text("x", encoding="utf-8")
    w.add_paths([f]); assert w.wait_for_probes()
    page.pwEdit.setText("a long password"); page.pwConfirmEdit.setText("a long password")
    page.primaryBtn.click(); until(lambda: page.mode == "results")


# ---------------------------------------------------------------- the Check page
@pytest.fixture
def engine(monkeypatch):
    return Engine(monkeypatch)


@pytest.fixture
def pdf(tmp_path):
    p = tmp_path / "report.pdf"; p.write_bytes(b"%PDF-original")
    return p


ALL = {"check", "picture", "unhide", "second"}


def agree(pg):
    assert pg.state == "ask" and pg.isolation.isVisible() and not pg.isolation.box.isChecked() and not pg.primaryBtn.isEnabled()
    pg.isolation.box.setChecked(True)
    assert pg.primaryBtn.isEnabled()
    pg.primaryBtn.click()


def test_one_answer_covers_all_that_is_done_with_a_file(w, engine, pdf):
    pg = w.checkPage; engine.refuse = ALL
    w.set_tab("check"); w.add_paths([pdf]); until(lambda: not w.busy)
    assert engine.asked == [("check", True)] and not pg.undoBtn.isVisible()
    agree(pg); until(lambda: pg.state == "found" and engine.drawn)
    pg.make(); until(lambda: pg.state == "ready" and len(engine.drawn) > 1)
    assert {what for what, isolated in engine.asked if not isolated} == ALL
    pg.save(); until(lambda: pg.state == "saved")
    w.add_paths([pdf]); until(lambda: not w.busy)                       # the same file again: asked again
    assert pg.state == "ask" and pg.isolated and engine.asked[-1] == ("check", True)


@pytest.mark.parametrize("what", ["unhide", "second"])
def test_isolation_that_fails_later_asks_and_makes_nothing(w, engine, pdf, what):
    pg = checked(w, pdf); engine.refuse = {what}
    pg.make(); until(lambda: pg.state == "ask")
    assert pg.copy is None and pg.undoBtn.isVisible()
    pg._pictures.clear()                                                # as if this page had still been loading
    pg.undoBtn.click()
    assert pg.state == "found" and pg.isolated and pg.primaryBtn.isEnabled()
    until(lambda: pg._pictures)
    pg.make(); until(lambda: pg.state == "ask")
    agree(pg); until(lambda: pg.state == "ready")
    assert engine.asked[-1][1] is False or engine.asked[-2][1] is False


def test_a_picture_that_is_not_isolated_asks_and_an_unsaved_copy_is_safe(w, engine, pdf, tmp_path):
    pg = checked(w, pdf); until(lambda: engine.drawn)
    engine.refuse = {"picture"}
    pg.make(); until(lambda: pg.state == "ask")
    assert pg.unsaved() and w.add_paths([pdf]) == 0
    w.switch_language("en")
    assert "not saved" in w.statusLine.text()
    pg.undoBtn.click()
    assert pg.state == "ready" and pg.retryBtn.isVisible() and pg.copy is not None
    pg.retryBtn.click(); until(lambda: pg.state == "ask")
    agree(pg); until(lambda: engine.drawn[-1][0])
    w.close()                                                           # said once; the copy is only in memory
    assert w.isVisible() and "not saved" in w.statusLine.text() and pg.copy is not None
    assert pg.state == "ready"
    pg.save(); until(lambda: pg.state == "saved")
    assert (tmp_path / "report.copy.pdf").read_bytes() == b"%PDF-copy"


def test_closing_a_second_time_gives_up_the_copy(w, engine, pdf):
    pg = checked(w, pdf)
    pg.make(); until(lambda: pg.state == "ready")
    w.set_tab("clean")
    w.close()
    assert w.isVisible() and w.view() == "check"
    w.close()
    assert not w.isVisible()


def test_a_page_picture_does_not_run_beside_the_trial_start(w, clean, engine, pdf):
    w.set_tab("check"); pg = checked(w, pdf); until(lambda: engine.drawn)
    pg._pictures.clear(); pg.show_page(1)                               # loading again
    w.set_tab("clean"); clean.can = True
    clean.primaryBtn.click()
    assert pg._picture is None and not pg._wait.isActive()
    until(lambda: clean.mode == "results" and not w.busy)
    n = len(engine.drawn)
    w.set_tab("check"); until(lambda: len(engine.drawn) > n)
