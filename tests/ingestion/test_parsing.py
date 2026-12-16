import logging
from pathlib import Path

import pytest
from docling_core.types.doc import DoclingDocument, SectionHeaderItem
from reportlab.pdfgen.canvas import Canvas
from structlog.testing import capture_logs

from hrcheck.ingestion import parsing
from hrcheck.ingestion.parsing import DocumentParsingError, parse_document

FIXTURES = Path(__file__).parent.parent / "fixtures"
HANDBOOK_PDF = FIXTURES / "handbook.pdf"
HANDBOOK_DOCX = FIXTURES / "handbook.docx"
# A sentence from the handbook body, used to check that no log line carries document text.
HANDBOOK_SENTENCE = "The standard working week is 40 hours"
# Each of the four chapters starts a page; "3 Leave" is the third.
HANDBOOK_PAGE_COUNT = 4
LEAVE_CHAPTER_PAGE = 3
CHAPTER_LEVEL = 1
SUBSECTION_LEVEL = 2


# Parsing loads Docling's models, so each handbook is parsed once per module.
@pytest.fixture(scope="module")
def handbook_pdf() -> DoclingDocument:
    return parse_document(HANDBOOK_PDF)


@pytest.fixture(scope="module")
def handbook_docx() -> DoclingDocument:
    return parse_document(HANDBOOK_DOCX)


def section_header(document: DoclingDocument, text: str) -> SectionHeaderItem:
    headers = [item for item in document.texts if isinstance(item, SectionHeaderItem)]
    return next(header for header in headers if header.text == text)


def test_pdf_keeps_page_numbers(handbook_pdf: DoclingDocument) -> None:
    annual_leave = section_header(handbook_pdf, "3.1 Annual leave")

    assert handbook_pdf.num_pages() == HANDBOOK_PAGE_COUNT
    assert [provenance.page_no for provenance in annual_leave.prov] == [LEAVE_CHAPTER_PAGE]


def test_docx_keeps_heading_levels(handbook_docx: DoclingDocument) -> None:
    assert section_header(handbook_docx, "3 Leave").level == CHAPTER_LEVEL
    assert section_header(handbook_docx, "3.1 Annual leave").level == SUBSECTION_LEVEL


@pytest.mark.parametrize("handbook", ["handbook_pdf", "handbook_docx"])
def test_table_is_kept(handbook: str, request: pytest.FixtureRequest) -> None:
    document: DoclingDocument = request.getfixturevalue(handbook)

    [leave_table] = document.tables
    cell_texts = {cell.text for cell in leave_table.data.table_cells}

    assert {"Years of service", "More than 5", "28"} <= cell_texts


@pytest.mark.parametrize(
    ("file_name", "content"),
    [
        ("notes.txt", b"Annual leave is 25 days."),
        ("text_named_as.pdf", b"Annual leave is 25 days."),
        ("garbage.docx", b"PK\x03\x04 not really a zip"),
        ("empty.pdf", b""),
        ("truncated.pdf", HANDBOOK_PDF.read_bytes()[:2000]),
    ],
)
def test_unreadable_files_are_rejected(tmp_path: Path, file_name: str, content: bytes) -> None:
    path = tmp_path / file_name
    path.write_bytes(content)

    with pytest.raises(DocumentParsingError) as rejection:
        parse_document(path)

    assert file_name not in str(rejection.value)


def test_missing_file_is_not_a_parsing_error(tmp_path: Path) -> None:
    # A wrong path is the caller's bug, not a bad upload.
    with pytest.raises(FileNotFoundError):
        parse_document(tmp_path / "missing.pdf")


def test_file_without_text_is_rejected(tmp_path: Path) -> None:
    # A blank page stands in for a scanned PDF: no text layer, and OCR is off.
    path = tmp_path / "scanned.pdf"
    blank_pdf = Canvas(str(path))
    blank_pdf.showPage()
    blank_pdf.save()

    with pytest.raises(DocumentParsingError, match="no text"):
        parse_document(path)


def test_page_limit_is_enforced(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(parsing, "MAX_PAGES", 1)

    with pytest.raises(DocumentParsingError):
        parse_document(HANDBOOK_PDF)


def test_size_limit_is_enforced(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(parsing, "MAX_FILE_BYTES", 1)

    with pytest.raises(DocumentParsingError):
        parse_document(HANDBOOK_PDF)


def test_logs_carry_no_document_text(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)

    with capture_logs() as structlog_events:
        parse_document(HANDBOOK_PDF)

    [parsed_event] = [event for event in structlog_events if event["event"] == "document parsed"]
    assert parsed_event["file_format"] == "pdf"
    assert parsed_event["page_count"] == HANDBOOK_PAGE_COUNT
    assert HANDBOOK_SENTENCE not in str(structlog_events)
    assert HANDBOOK_SENTENCE not in caplog.text
