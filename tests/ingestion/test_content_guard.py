from typing import TYPE_CHECKING

import pytest
from docling_core.types.doc import (
    BoundingBox,
    DoclingDocument,
    ProvenanceItem,
    TableCell,
    TableData,
)
from structlog.testing import capture_logs

from hrcheck.ingestion.content_guard import ForbiddenContentError, reject_forbidden_content

if TYPE_CHECKING:
    from collections.abc import Callable

PEOPLE_TABLE_HEADER = ("Employee No.", "Base salary")
PEOPLE_TABLE_ROW = ("4471", "3,412.00")
PEOPLE_TABLE_PAGE = 3


def on_page(page_no: int) -> ProvenanceItem:
    anywhere = BoundingBox(l=0, t=0, r=1, b=1)
    return ProvenanceItem(page_no=page_no, bbox=anywhere, charspan=(0, 0))


def a_cell(
    text: str, row: int, first_column: int, last_column: int, *, is_header: bool
) -> TableCell:
    return TableCell(
        text=text,
        start_row_offset_idx=row,
        end_row_offset_idx=row + 1,
        start_col_offset_idx=first_column,
        end_col_offset_idx=last_column + 1,
        col_span=last_column - first_column + 1,
        column_header=is_header,
    )


def a_document_with_table(
    cells: list[TableCell], *, rows: int, columns: int, page: int | None
) -> DoclingDocument:
    document = DoclingDocument(name="policy")
    data = TableData(num_rows=rows, num_cols=columns, table_cells=cells)
    document.add_table(data=data, prov=None if page is None else on_page(page))
    return document


def a_table(*rows: tuple[str, ...], page: int | None = None) -> DoclingDocument:
    """One table whose cells carry no header marking, as Docling reads a DOCX or a plain grid."""
    return _a_table_document(rows, marked_header_rows=0, page=page)


def a_table_with_marked_header(*rows: tuple[str, ...], page: int | None = None) -> DoclingDocument:
    """One table whose first row cells are marked as column headers."""
    return _a_table_document(rows, marked_header_rows=1, page=page)


def _a_table_document(
    rows: tuple[tuple[str, ...], ...], *, marked_header_rows: int, page: int | None
) -> DoclingDocument:
    cells = [
        a_cell(
            text,
            row_index,
            column_index,
            column_index,
            is_header=row_index < marked_header_rows,
        )
        for row_index, row in enumerate(rows)
        for column_index, text in enumerate(row)
    ]
    return a_document_with_table(cells, rows=len(rows), columns=len(rows[0]), page=page)


def test_forbidden_content_error_is_a_value_error() -> None:
    assert issubclass(ForbiddenContentError, ValueError)


def test_person_column_alone_passes() -> None:
    reject_forbidden_content(a_table(("Employee name", "Department"), ("Jane Doe", "Finance")))


def test_data_column_alone_passes() -> None:
    reject_forbidden_content(a_table(("Grade", "Base salary"), ("G1", "3,000.00")))


@pytest.mark.parametrize(
    "header", [("Employee group", "Overtime pay"), ("Grade name", "Minimum salary")]
)
def test_policy_tables_pass(header: tuple[str, str]) -> None:
    reject_forbidden_content(a_table(header, ("Managers", "Time off in lieu")))


@pytest.mark.parametrize("build_table", [a_table, a_table_with_marked_header])
def test_filled_people_table_is_rejected(build_table: Callable[..., DoclingDocument]) -> None:
    document = build_table(PEOPLE_TABLE_HEADER, PEOPLE_TABLE_ROW, page=PEOPLE_TABLE_PAGE)

    with pytest.raises(ForbiddenContentError) as rejection:
        reject_forbidden_content(document)

    assert str(rejection.value) == (
        "looks like a record about individual employees: a table on page 3 lists people with salary"
    )


def test_table_without_page_names_no_page() -> None:
    document = a_table(PEOPLE_TABLE_HEADER, PEOPLE_TABLE_ROW)

    with pytest.raises(ForbiddenContentError) as rejection:
        reject_forbidden_content(document)

    assert str(rejection.value) == (
        "looks like a record about individual employees: a table lists people with salary"
    )


def test_blank_people_table_passes() -> None:
    reject_forbidden_content(a_table(PEOPLE_TABLE_HEADER, ("____", "...."), ("", " - ")))


def test_row_must_fill_both_columns() -> None:
    reject_forbidden_content(a_table(("Name", "Net pay"), ("Jane Doe", ""), ("", "3,412.00")))


def test_spanning_header_covers_every_column_it_spans() -> None:
    cells = [
        a_cell("Employee name", 0, 0, 0, is_header=True),
        a_cell("Pay (EUR)", 0, 1, 2, is_header=True),
        a_cell("Jane Doe", 1, 0, 0, is_header=False),
        a_cell("", 1, 1, 1, is_header=False),
        a_cell("3,412.00", 1, 2, 2, is_header=False),
    ]
    document = a_document_with_table(cells, rows=2, columns=3, page=None)

    with pytest.raises(ForbiddenContentError) as rejection:
        reject_forbidden_content(document)

    assert str(rejection.value).endswith("lists people with pay")


def test_rejection_is_logged_without_document_text() -> None:
    document = a_table(("Employee name", "Net pay"), ("Jane Doe", "3,412.00"), page=3)

    with capture_logs() as events, pytest.raises(ForbiddenContentError):
        reject_forbidden_content(document)

    assert events == [
        {"event": "document rejected", "log_level": "warning", "rule": "people_table", "page": 3}
    ]
    assert "Jane Doe" not in str(events)
    assert "3,412.00" not in str(events)


def test_passing_document_logs_nothing() -> None:
    with capture_logs() as events:
        reject_forbidden_content(a_table(("Grade", "Base salary"), ("G1", "3,000.00")))

    assert events == []


def test_document_is_not_changed() -> None:
    document = a_table(PEOPLE_TABLE_HEADER, PEOPLE_TABLE_ROW, page=3)
    before = document.model_dump()

    with pytest.raises(ForbiddenContentError):
        reject_forbidden_content(document)

    assert document.model_dump() == before
