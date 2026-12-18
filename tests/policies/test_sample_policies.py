"""The sample policies, PDFs as an HR team provides them, parse into their expected sections."""

from pathlib import Path

import pytest

from hrcheck.document_metadata import DocumentMetadata
from hrcheck.ingestion.parsing import parse_document
from hrcheck.ingestion.splitting import Section, split_into_sections

POLICIES_DIR = Path(__file__).parents[2] / "policies"
# Each policy's stem -> a section its e2e question is answered from (the last section path element).
PINNED_SECTIONS = {
    "leave-policy": "4.1 Sick leave entitlement",
    "working-hours-and-remote-work-policy": "3.1 Ramadan working hours",
    "travel-and-expenses-policy": "5.1 Mileage",
    "code-of-conduct-and-disciplinary-policy": "4.1 Gifts and hospitality",
    "probation-performance-and-end-of-service-policy": "6.1 Gratuity calculation",
}
MIN_PAGES = 3
MAX_PAGES = 6


@pytest.fixture(scope="module", params=sorted(PINNED_SECTIONS))
def parsed_policy(request: pytest.FixtureRequest) -> tuple[str, int, list[Section]]:
    # Parsing loads Docling's models, so each policy is parsed once.
    stem: str = request.param
    document = parse_document(POLICIES_DIR / f"{stem}.pdf")
    return stem, document.num_pages(), split_into_sections(document)


def test_policy_has_its_pinned_section(parsed_policy: tuple[str, int, list[Section]]) -> None:
    stem, _, sections = parsed_policy

    assert PINNED_SECTIONS[stem] in {section.section_path[-1] for section in sections}


def test_title_is_not_merged_into_the_first_chapter(
    parsed_policy: tuple[str, int, list[Section]],
) -> None:
    _, _, sections = parsed_policy

    assert sections[0].section_path == ("1 Purpose and scope", "1.1 Who this policy covers")


def test_every_section_has_pages(parsed_policy: tuple[str, int, list[Section]]) -> None:
    _, _, sections = parsed_policy

    assert sections
    assert all(s.page_start is not None and s.page_end is not None for s in sections)


def test_policy_has_three_to_six_pages(parsed_policy: tuple[str, int, list[Section]]) -> None:
    _, page_count, _ = parsed_policy

    assert MIN_PAGES <= page_count <= MAX_PAGES


def test_every_pdf_is_a_known_policy() -> None:
    assert {pdf.stem for pdf in POLICIES_DIR.glob("*.pdf")} == set(PINNED_SECTIONS)


def test_metadata_is_valid() -> None:
    for stem in PINNED_SECTIONS:
        DocumentMetadata.model_validate_json((POLICIES_DIR / f"{stem}.json").read_bytes())
