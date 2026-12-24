"""Text files on the Check page: which files are read as text, what is shown, and the copy."""
import codecs
import os
import time
from pathlib import Path

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from shiva import errors  # noqa: E402
from shiva import text_model as x  # noqa: E402
from shiva.gui import MainWindow  # noqa: E402
from shiva.metadata import CleanError, runner, text_hidden  # noqa: E402
from test_check_page import checked, plain, rows, until  # noqa: E402

QApplication.instance() or QApplication([])
SECRET = "send the file"
TAGS = "".join(chr(0xE0000 + ord(c)) for c in SECRET)


@pytest.fixture
def w():
    win = MainWindow()
    win.resize(1000, 700); win.show(); QApplication.processEvents()
    yield win


@pytest.fixture(autouse=True)
def no_helper(monkeypatch):
    """Text never needs the helper that reads PDFs."""
    def refuse(*_a, **_k):
        raise CleanError("not a PDF")
    monkeypatch.setattr(runner, "inspect_bytes", refuse)


def file(tmp_path, text, name="note.txt", codec="utf-8", bom=b"") -> Path:
    p = tmp_path / name
    p.write_bytes(bom + text.encode(codec))
    return p


def saved(w, pg):
    pg.primaryBtn.click()
    until(lambda: pg.state != "saving" and not w.busy)
    return pg


# ---------------------------------------------------------------- what is read as text

@pytest.mark.parametrize("codec, bom", [("utf-8", b""), ("utf-8", codecs.BOM_UTF8), ("utf-16-le", codecs.BOM_UTF16_LE), ("utf-16-be", codecs.BOM_UTF16_BE)])
@pytest.mark.parametrize("end", ["\n", "\r\n"])
def test_a_copy_keeps_encoding_mark_and_line_ends(w, tmp_path, codec, bom, end):
    src = file(tmp_path, f"one{end}two{TAGS}{end}\U0001f600", codec=codec, bom=bom)
    before = src.read_bytes()
    pg = saved(w, checked(w, src))
    assert pg.state == "saved" and pg.saved.name == "note.copy.txt"
    assert pg.saved.read_bytes() == bom + f"one{end}two{end}\U0001f600".encode(codec)
    assert src.read_bytes() == before


@pytest.mark.parametrize("data, name, said", [
    ("\u4e2d\u6587\u6e2c\u8a66".encode("cp950"), "a.txt", x.NOT_UNICODE), (b"PK\x03\x04\0\0", "a.docx", x.NO_TEXT), (b"a\0b", "a.txt", x.NO_TEXT),
    (b"{\\rtf1 hello}", "a.txt", x.RICH_TEXT), (b"hello", "a.RTF", x.RICH_TEXT), (b"a" * (x.LIMIT + 1), "a.txt", x.TOO_LARGE),
    (codecs.BOM_UTF32_LE + "ab".encode("utf-32-le"), "a.txt", x.NO_TEXT), (codecs.BOM_UTF16_LE + b"\x00\xd8", "a.txt", x.NOT_UNICODE),
    (b"plain words", "a.pdf", "This file can't be opened as a PDF.")])
def test_files_that_are_refused(w, tmp_path, data, name, said):
    p = tmp_path / name; p.write_bytes(data)
    pg = checked(w, p)
    assert pg.state == "failed" and pg.emptyState.headLabel.text() == said


def test_a_text_that_mentions_the_mark_of_a_pdf(w, tmp_path):
    pg = checked(w, file(tmp_path, "a file starts with %PDF-1.4" + TAGS))
    assert pg.state == "found" and x.AS_TEXT in pg.banner.text() and "Places: 1" in pg.banner.text()


def test_a_pdf_with_text_before_its_mark_goes_to_the_reader(w, tmp_path, monkeypatch):
    seen = []
    def inspect(data, _cancel=None, *, isolated=True):
        seen.append(data)
        raise CleanError("slow", code=errors.NOT_ISOLATED)
    monkeypatch.setattr(runner, "inspect_bytes", inspect)
    pg = checked(w, file(tmp_path, "\n%PDF-1.4\n1 0 obj text"))
    assert seen and pg.state == "ask"


# ---------------------------------------------------------------- what the page shows

def test_findings_and_the_place_in_the_text(w, tmp_path):
    pg = checked(w, file(tmp_path, "\U0001f600 one\ntwo " + TAGS + "end \u202e\nthree\u200b"))
    assert pg.primaryBtn.text() == "Save copy" and pg.primaryBtn.isVisible() and pg.right.currentWidget() is pg.excerpt
    assert [(t, [plain(r) for r in rs]) for t, rs in rows(pg)] == [
        ("Hidden (2)", [f"Line 2: Hidden text: {SECRET}", "Line 2: Changed reading order: [U+202E]"]), ("With normal uses (1)", ["Line 3: Can hide data: [U+200B]"])]
    shown = pg.excerpt.toPlainText()
    assert shown.startswith("\U0001f600 one\ntwo [U+E0073]") and "[+1]end [U+202E]\nthree[U+200B]" in shown
    assert pg.detail.isVisible() and pg.detail.toPlainText() == SECRET
    pg.nextBtn.click()
    mark, = pg.excerpt.extraSelections()
    assert mark.cursor.selectedText() == "[U+202E]" and not pg.detail.isVisible()


def test_normal_writing_is_not_written_out_in_the_excerpt():
    text = "\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645 \U0001f469\u200d\U0001f680 " + "\u202e" + "a" * 1000
    report = text_hidden.inspect_text(text)
    before, marked, after = x.excerpt(text, report, (report.hidden[0].start, report.hidden[0].end))
    assert before == text[:text.index("\u202e")] and marked == "[U+202E]" and after == "a" * x.AROUND


def test_a_long_run_does_not_fill_the_excerpt():
    text = "a" + "\u2062" * 5000 + "b"
    report = text_hidden.inspect_text(text)
    for span in ((1, 5001), (5001, 5002)):
        shown = "".join(x.excerpt(text, report, span))
        assert "[U+2062][+" in shown and shown.endswith("b") and len(shown) < 500


def test_nothing_found(w, tmp_path):
    pg = checked(w, file(tmp_path, "plain words"))
    assert pg.banner.text() == x.NOTHING and not pg.primaryBtn.isVisible() and pg.excerpt.toPlainText() == "plain words"
    pg.start()
    assert w.statusLine.text() == "No copy to make: these checks found no characters to remove."


@pytest.mark.parametrize("name, tags, said", [
    ("a.txt", TAGS, []), ("a.md", "", [x.ONLY_CHARACTERS]), ("a.html", TAGS, [x.ONLY_CHARACTERS, x.CODE]), ("a.py", "", []), ("a.py", TAGS, [x.CODE])])
def test_notes_for_the_kind_of_file(w, tmp_path, name, tags, said):
    pg = checked(w, file(tmp_path, "text" + tags, name))
    assert pg.noteLabel.text().split("\n") == (said or [""]) and pg.noteLabel.isVisible() is bool(said)


# ---------------------------------------------------------------- the copy

def test_characters_with_normal_uses_stay_unless_the_box_is_ticked(w, tmp_path):
    src = file(tmp_path, "a\u200bb\ue000", "NOTES.md")
    pg = checked(w, src)
    assert not pg.banner.text().startswith("\u26a0") and not pg.primaryBtn.isVisible()
    assert pg.faintCheck.text().endswith("(1)")                          # the private use character is always kept
    pg.faintCheck.setChecked(True)
    assert pg.primaryBtn.isVisible() and x.ALSO_WARNING in pg.noteLabel.text()
    saved(w, pg)
    assert pg.saved.name == "NOTES.copy.md" and pg.saved.read_text("utf-8") == "ab\ue000"
    assert "still in the copy. Places: 1." in pg.banner.text() and pg.primaryBtn.text() == "Show in folder"


def test_hidden_characters_go_and_the_others_stay(w, tmp_path):
    pg = saved(w, checked(w, file(tmp_path, "a\u200bb" + TAGS)))
    assert pg.saved.read_text("utf-8") == "a\u200bb" and [t for t, _r in rows(pg)] == ["With normal uses (1)"]
    assert pg.excerpt.toPlainText() == "a[U+200B]b"


def test_an_existing_copy_is_not_overwritten(w, tmp_path):
    (tmp_path / "note.copy.txt").write_bytes(b"mine")
    pg = saved(w, checked(w, file(tmp_path, "a" + TAGS)))
    assert pg.saved.name == "note.copy (1).txt" and (tmp_path / "note.copy.txt").read_bytes() == b"mine"


def test_no_copy_that_does_not_pass(w, tmp_path, monkeypatch):
    src = file(tmp_path, "a" + TAGS)
    pg = checked(w, src)
    monkeypatch.setattr(text_hidden, "clean_text", lambda _t, _also=False: None)
    saved(w, pg)
    assert pg.state == "found" and x.NO_COPY in pg.banner.text() and list(tmp_path.iterdir()) == [src]


def test_a_failed_save_offers_another_folder(w, tmp_path, monkeypatch):
    pg = checked(w, file(tmp_path, "a" + TAGS))
    real = runner.write_new
    def full(*_a):
        raise OSError("full")
    monkeypatch.setattr(runner, "write_new", full)
    saved(w, pg)
    assert pg.state == "found" and pg.folderBtn.isVisible()
    monkeypatch.setattr(runner, "write_new", real)
    other = tmp_path / "other"; other.mkdir()
    pg.folder = other
    saved(w, pg)
    assert pg.saved == other / "note.copy.txt"


def test_a_pdf_after_a_text_starts_clean(w, tmp_path, monkeypatch):
    from test_check_page import answer
    pg = checked(w, file(tmp_path, "a" + TAGS))
    monkeypatch.setattr(runner, "inspect_bytes", lambda *_a, **_k: answer())
    monkeypatch.setattr(runner, "page_picture", lambda *_a, **_k: (2, 2, bytes(12)))
    p = tmp_path / "b.pdf"; p.write_bytes(b"%PDF-")
    checked(w, p)
    assert pg.state == "found" and pg.right.currentWidget() is not pg.excerpt and not pg.primaryBtn.isVisible()



def test_what_may_be_a_pdf_never_becomes_a_clean_text(w, tmp_path):
    """The reader fails here as it does when it stops half way: without a code."""
    pg = checked(w, file(tmp_path, "%PDF-1.4\n1 0 obj"))
    assert pg.state == "failed" and pg.emptyState.headLabel.text() == "This file couldn't be checked."


def test_a_very_long_hidden_text_is_shown_in_part(w, tmp_path):
    n = 1_000_000
    start = time.monotonic()
    pg = checked(w, file(tmp_path, "a" + "\U000e0061" * n))
    assert len(pg.detail.toPlainText()) < 1200 and str(n) in pg.detail.toPlainText()
    assert len(pg._full_text(pg._row())) < 51_000 and time.monotonic() - start < 20


def test_closing_during_a_save_that_fails_keeps_the_window(w, tmp_path, monkeypatch):
    pg = checked(w, file(tmp_path, "a" + TAGS))
    def full(*_a):
        time.sleep(0.3)
        raise OSError("full")
    monkeypatch.setattr(runner, "write_new", full)
    pg.primaryBtn.click(); w.close()
    until(lambda: pg.state == "found")
    assert w.isVisible() and "couldn't be saved" in w.statusLine.text()


def test_the_folder_button_goes_when_there_is_nothing_to_copy(w, tmp_path, monkeypatch):
    pg = checked(w, file(tmp_path, "a\u200bb"))
    pg.faintCheck.setChecked(True)
    def full(*_a):
        raise OSError("full")
    monkeypatch.setattr(runner, "write_new", full)
    saved(w, pg)
    assert pg.folderBtn.isVisible()
    pg.faintCheck.setChecked(False)
    assert not pg.folderBtn.isVisible()


def test_the_name_of_a_copy_fits():
    from shiva.gui import check
    for ending in ("", ".pdf", ".markdown"):
        path = Path("n" * (255 - len(ending)) + ending)
        for tail in (ending, ".pdf"):
            assert len(check.copy_stem(path, tail) + " (9999)" + tail) <= 255
