from functools import cache
from pathlib import Path

import pytest
from docling_core.types.doc import (
    BoundingBox,
    DocItemLabel,
    DoclingDocument,
    ProvenanceItem,
    SectionHeaderItem,
)
from structlog.testing import capture_logs
from transformers import PreTrainedTokenizerFast

from hrcheck.ingestion.parsing import parse_document
from hrcheck.ingestion.splitting import (
    MAX_SECTION_TOKENS,
    TOKENIZER_MODEL,
    Section,
    split_into_sections,
)

FIXTURES = Path(__file__).parent.parent / "fixtures"
HANDBOOK_TITLE = "Example Corp Employee Handbook"
ANNUAL_LEAVE_PATH = ("3 Leave", "3.1 Annual leave")
LEAVE_CHAPTER_PAGE = 3
# A row of the leave table, written as a Markdown table row.
LONG_SERVICE_LEAVE_ROW = "| More than 5 | 28 |"
# Every "n.m" subsection of the handbook, in reading order.
HANDBOOK_SUBSECTIONS = [
    "1.1 About this handbook",
    "1.2 Who this handbook covers",
    "2.1 Standard hours",
    "2.2 Overtime",
    "3.1 Annual leave",
    "3.2 Sick leave",
    "3.3 Parental leave",
    "4.1 Eligibility",
    "4.2 Equipment",
]
OVERTIME_HEADING = "2.2 Overtime"


@pytest.fixture(scope="module")
def pdf_sections() -> list[Section]:
    return split_into_sections(parse_document(FIXTURES / "handbook.pdf"))


@pytest.fixture(scope="module")
def docx_sections() -> list[Section]:
    return split_into_sections(parse_document(FIXTURES / "handbook.docx"))


def section_at(sections: list[Section], path: tuple[str, ...]) -> Section:
    section = next((section for section in sections if section.section_path == path), None)
    assert section is not None, f"no section at {path}"
    return section


@cache
def embedding_tokenizer() -> PreTrainedTokenizerFast:
    return PreTrainedTokenizerFast.from_pretrained(TOKENIZER_MODEL)


def token_count(text: str) -> int:
    return len(embedding_tokenizer().tokenize(text))


def on_page(page_no: int) -> ProvenanceItem:
    anywhere = BoundingBox(l=0, t=0, r=1, b=1)
    return ProvenanceItem(page_no=page_no, bbox=anywhere, charspan=(0, 0))


def a_pdf_like_document(*paragraphs: tuple[str, int]) -> DoclingDocument:
    """One flat level-1 heading, as Docling reads PDFs, over the given (text, page) paragraphs."""
    document = DoclingDocument(name="policy")
    _, first_page = paragraphs[0]
    document.add_heading(OVERTIME_HEADING, level=1, prov=on_page(first_page))
    for text, page_no in paragraphs:
        document.add_text(label=DocItemLabel.TEXT, text=text, prov=on_page(page_no))
    return document


def a_document_under_headings(*headings: tuple[str, int]) -> DoclingDocument:
    """The given (text, Docling level) headings, then one paragraph under the last of them."""
    document = DoclingDocument(name="policy")
    for text, level in headings:
        document.add_heading(text, level=level, prov=on_page(1))
    document.add_text(label=DocItemLabel.TEXT, text="Up to five days.", prov=on_page(1))
    return document


@pytest.mark.parametrize(
    ("heading", "expected_path"),
    [
        (("3.1.1 Carry-over", 1), ("3 Leave", "3.1 Annual leave", "3.1.1 Carry-over")),
        (("3.2. Sick leave", 1), ("3 Leave", "3.2. Sick leave")),
        (("4 Remote work", 2), ("4 Remote work",)),
        # Four digits read as a year, not a section number, so Docling's level 2 stays.
        (("2026 update", 2), ("3 Leave", "2026 update")),
    ],
)
def test_heading_depth_comes_from_its_number(
    heading: tuple[str, int], expected_path: tuple[str, ...]
) -> None:
    flat_pdf_headings = [("3 Leave", 1), ("3.1 Annual leave", 1)]
    document = a_document_under_headings(*flat_pdf_headings, heading)

    [section] = split_into_sections(document)

    assert section.section_path == expected_path


def test_pdf_section_has_its_numbered_path_and_page(pdf_sections: list[Section]) -> None:
    annual_leave = section_at(pdf_sections, ANNUAL_LEAVE_PATH)

    assert annual_leave.page_start == LEAVE_CHAPTER_PAGE
    assert annual_leave.page_end == LEAVE_CHAPTER_PAGE


def test_docx_section_has_its_path_but_no_pages(docx_sections: list[Section]) -> None:
    annual_leave = section_at(docx_sections, ANNUAL_LEAVE_PATH)

    assert annual_leave.page_start is None
    assert annual_leave.page_end is None


@pytest.mark.parametrize("handbook", ["pdf_sections", "docx_sections"])
def test_every_subsection_becomes_one_section_in_order(
    handbook: str, request: pytest.FixtureRequest
) -> None:
    sections: list[Section] = request.getfixturevalue(handbook)

    leaf_headings = [section.section_path[-1] for section in sections]

    assert leaf_headings == HANDBOOK_SUBSECTIONS


@pytest.mark.parametrize("handbook", ["pdf_sections", "docx_sections"])
def test_every_handbook_section_is_under_the_limit(
    handbook: str, request: pytest.FixtureRequest
) -> None:
    sections: list[Section] = request.getfixturevalue(handbook)

    assert all(token_count(section.text) <= MAX_SECTION_TOKENS for section in sections)


@pytest.mark.parametrize("handbook", ["pdf_sections", "docx_sections"])
def test_title_is_left_out_of_every_path(handbook: str, request: pytest.FixtureRequest) -> None:
    sections: list[Section] = request.getfixturevalue(handbook)

    assert all(HANDBOOK_TITLE not in section.section_path for section in sections)


@pytest.mark.parametrize("handbook", ["pdf_sections", "docx_sections"])
def test_text_starts_with_the_path_and_keeps_the_table(
    handbook: str, request: pytest.FixtureRequest
) -> None:
    sections: list[Section] = request.getfixturevalue(handbook)

    annual_leave = section_at(sections, ANNUAL_LEAVE_PATH)

    assert annual_leave.text.startswith("3 Leave\n3.1 Annual leave\nThe leave year runs")
    assert LONG_SERVICE_LEAVE_ROW in annual_leave.text


def test_section_over_a_page_break_spans_both_pages() -> None:
    document = a_pdf_like_document(("Overtime needs approval.", 2), ("It is paid at 1.25.", 3))

    [overtime] = split_into_sections(document)

    assert (overtime.page_start, overtime.page_end) == (2, 3)


def test_oversized_section_is_split_under_the_limit() -> None:
    sentence = "Approved overtime is paid at 1.25 times the normal hourly rate. "
    # ~15 tokens a sentence, so 200 sentences are several times the limit.
    long_paragraph = sentence * 200
    document = a_pdf_like_document((long_paragraph, 2))

    sections = split_into_sections(document)

    assert len(sections) > 1
    assert all(section.section_path == (OVERTIME_HEADING,) for section in sections)
    assert all(token_count(section.text) <= MAX_SECTION_TOKENS for section in sections)


def test_input_document_is_not_changed() -> None:
    document = a_pdf_like_document(("Overtime needs approval.", 2))

    split_into_sections(document)

    [heading] = [item for item in document.texts if isinstance(item, SectionHeaderItem)]
    assert heading.level == 1


def test_split_logs_the_count_without_text() -> None:
    document = a_pdf_like_document(("Overtime needs approval.", 2))

    with capture_logs() as events:
        split_into_sections(document)

    assert events == [{"event": "document split", "log_level": "info", "section_count": 1}]
