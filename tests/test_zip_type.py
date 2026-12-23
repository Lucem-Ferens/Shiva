"""The window guesses the type of a ZIP file without unpacking it; the helper settles it on the bytes it cleans."""
import io
import zipfile

import pytest

from shiva.metadata import CleanError, Unsupported, dispatch, epub, office, runner, zipclean

ODT = "application/vnd.oasis.opendocument.text"
MACRO = "application/vnd.ms-word.document.macroEnabled.main+xml"


def _docx() -> dict:
    from test_metadata_office import docx_parts
    return docx_parts()


def pack(parts: dict, stored=()) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(name, data, zipfile.ZIP_STORED if name in stored else zipfile.ZIP_DEFLATED)
    return b.getvalue()


def guess(data: bytes):
    return dispatch.zip_type(io.BytesIO(data))


@pytest.fixture
def no_parsing(monkeypatch):
    """Whatever unpacks or parses ends the test: the window must not get there."""
    class Parsed(BaseException):        # no "except Exception" on the way can hide it
        pass

    def boom(*_a, **_k):
        raise Parsed
    for where, name in ((office, "sniff"), (epub, "sniff"), (zipclean, "parse_tree"), (zipfile.zlib, "decompressobj")):
        monkeypatch.setattr(where, name, boom)


def test_types_are_guessed_without_unpacking(no_parsing):
    assert guess(pack(_docx())) == "docx"
    assert guess(pack({"[Content_Types].xml": "x", "xl/workbook.xml": "x"})) == "xlsx"
    assert guess(pack({"[Content_Types].xml": "x", "ppt/presentation.xml": "x"})) == "pptx"
    assert guess(pack({"mimetype": ODT, "content.xml": "x"}, stored=("mimetype",))) == "odt"
    assert guess(pack({"mimetype": "application/epub+zip"}, stored=("mimetype",))) == "epub"
    assert guess(pack({"mimetype": ODT + "\x1c"}, stored=("mimetype",))) == "odt"      # as the helper reads it
    assert guess(pack({"mimetype": "application/x-krita"}, stored=("mimetype",))) is None
    assert guess(pack({"a.jpg": "x"})) == "zip"


@pytest.mark.parametrize("data", [
    pack({"mimetype": ODT}),                                                        # packed: cannot be read here
    pack({"[Content_Types].xml": "x", "word/a.xml": "x", "xl/b.xml": "x"}),
    pack({"[Content_Types].xml": "x", "3D/model.xml": "x"}),
    b"PK\x03\x04 cut off",
])
def test_what_is_not_certain_is_left_to_the_helper(data, no_parsing):
    assert guess(data) == "zip"


def test_a_small_zip_in_front_of_a_huge_file_is_not_parsed(no_parsing):
    status, why = runner.classify_file(io.BytesIO(pack({"[Content_Types].xml": "x"})), runner.MAX_BYTES + 1)
    assert status == "unsupported" and "256 MB" in why


def test_the_content_decides_in_the_helper():
    docx, plain = pack(_docx()), pack({"a.txt": "x"})
    assert dispatch.settle("docx", docx) == dispatch.settle("zip", docx) == "docx"
    assert dispatch.settle("zip", plain) == "zip" and dispatch.settle("png", b"\x89PNG") == "png"
    for fmt, data in (("xlsx", docx), ("docx", plain), ("png", docx), ("zip", b"%PDF-1.4")):
        with pytest.raises(CleanError, match="not the type shown"):
            dispatch.settle(fmt, data)
    with pytest.raises(Unsupported):
        dispatch.settle("odt", b"no zip at all")


def test_the_helper_refuses_a_file_that_only_looks_like_a_document(tmp_path):
    parts = _docx()
    parts["[Content_Types].xml"] = parts["[Content_Types].xml"].replace(
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml", MACRO) \
        if isinstance(parts["[Content_Types].xml"], str) else parts["[Content_Types].xml"].replace(
        b"application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml", MACRO.encode())
    p = tmp_path / "a.docm"
    p.write_bytes(pack(parts))
    assert runner.classify(p) == ("supported", "docx")
    with pytest.raises(Unsupported, match="cannot be cleaned yet"):
        runner.clean_file(p)
    with pytest.raises(CleanError):
        runner.scan_categories(p)
    assert [x.name for x in tmp_path.iterdir()] == ["a.docm"]


def test_a_document_is_never_encrypted_uncleaned_because_its_type_was_wrong(tmp_path):
    from shiva import clean_pipeline
    p = tmp_path / "a.docx"
    p.write_bytes(pack({"[Content_Types].xml": "<broken", "word/document.xml": "x"}))
    with pytest.raises(CleanError):
        clean_pipeline.clean_encrypt_verify_shred(p, "pw", allow_unclean=True)
    assert [x.name for x in tmp_path.iterdir()] == ["a.docx"]


def test_a_document_the_window_took_for_a_plain_zip_is_cleaned_as_a_document():
    data = pack(_docx())
    assert runner.clean_bytes(data, "zip", {}).removed == runner.clean_bytes(data, "docx", {}).removed != []
