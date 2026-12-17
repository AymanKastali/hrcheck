"""Refuses documents that hold personal data, so HR records never enter the policy index.

The guard looks at a parsed document and rejects the whole file; it never cuts out the offending
part. Logs carry the rule and page only: document text, names and amounts must not reach them.
"""

import re
from typing import TYPE_CHECKING, NoReturn

import structlog

if TYPE_CHECKING:
    from docling_core.types.doc import DoclingDocument, TableCell, TableItem

PERSON_COLUMN_HEADERS = frozenset(
    {
        "name",
        "full name",
        "employee",
        "employee name",
        "employee id",
        "employee no",
        "employee number",
        "staff id",
        "staff number",
        "personnel number",
    }
)
# Order decides which term a column is reported by ("net pay" -> "pay").
PERSONAL_DATA_COLUMN_TERMS = (
    "salary",
    "pay",
    "gross",
    "net",
    "wage",
    "bonus",
    "compensation",
    "rating",
    "performance",
    "disciplinary",
    "birth",
    "national id",
    "social security",
    "iban",
    "bank account",
)
PEOPLE_TABLE_RULE = "people_table"
REJECTION_PREFIX = "looks like a record about individual employees"

TRAILING_PARENTHETICAL = re.compile(r"\s*\([^)]*\)\s*$")
PUNCTUATION_AND_UNDERSCORES = re.compile(r"[\W_]+")
PLACEHOLDER_ONLY = re.compile(r"[_.\-\s]*")

logger = structlog.get_logger(__name__)


class ForbiddenContentError(ValueError):
    """The document holds content the assistant must never index; the message says why."""


def reject_forbidden_content(document: DoclingDocument) -> None:
    """Raise `ForbiddenContentError` when `document` breaks a rule; `document` is not changed."""
    for table in document.tables:
        data_terms = _terms_of_people_table(table)
        if data_terms:
            page = _first_page_of(table)
            where = "a table" if page is None else f"a table on page {page}"
            _reject(
                PEOPLE_TABLE_RULE,
                f"{REJECTION_PREFIX}: {where} lists people with {', '.join(data_terms)}",
                page,
            )


def _normalised(text: str) -> str:
    without_unit = TRAILING_PARENTHETICAL.sub("", text.lower())
    return PUNCTUATION_AND_UNDERSCORES.sub(" ", without_unit).strip()


def _is_blank(text: str) -> bool:
    return PLACEHOLDER_ONLY.fullmatch(text) is not None


def _header_row_count(grid: list[list[TableCell]]) -> int:
    """Rows up to the last one with a marked header cell; 1 when no cell is marked."""
    marked_rows = [index for index, row in enumerate(grid) if any(c.column_header for c in row)]
    return marked_rows[-1] + 1 if marked_rows else 1


def _reject(rule: str, reason: str, page: int | None = None) -> NoReturn:
    if page is None:
        logger.warning("document rejected", rule=rule)
    else:
        logger.warning("document rejected", rule=rule, page=page)
    raise ForbiddenContentError(reason)


def _first_page_of(table: TableItem) -> int | None:
    return table.prov[0].page_no if table.prov else None


def _terms_of_people_table(table: TableItem) -> list[str]:
    """The personal-data terms of the table's columns; none when no row lists a person."""
    grid = table.data.grid
    if not grid:
        return []
    header_rows = grid[: _header_row_count(grid)]
    body_rows = grid[len(header_rows) :]

    person_columns = _person_columns(header_rows)
    term_by_data_column = _data_term_by_column(header_rows)
    data_columns = list(term_by_data_column)
    lists_a_person_with_data = any(
        _has_filled_cell(row, person_columns) and _has_filled_cell(row, data_columns)
        for row in body_rows
    )
    if not lists_a_person_with_data:
        return []
    return list(dict.fromkeys(term_by_data_column.values()))


def _person_columns(header_rows: list[list[TableCell]]) -> list[int]:
    column_count = len(header_rows[0])
    return [
        column
        for column in range(column_count)
        if any(_normalised(row[column].text) in PERSON_COLUMN_HEADERS for row in header_rows)
    ]


def _data_term_by_column(header_rows: list[list[TableCell]]) -> dict[int, str]:
    column_count = len(header_rows[0])
    return {
        column: term
        for column in range(column_count)
        if (term := _personal_data_term_of(header_rows, column))
    }


def _has_filled_cell(row: list[TableCell], columns: list[int]) -> bool:
    return any(not _is_blank(row[column].text) for column in columns)


def _personal_data_term_of(header_rows: list[list[TableCell]], column: int) -> str | None:
    headers = [f" {_normalised(row[column].text)} " for row in header_rows]
    return next(
        (
            term
            for term in PERSONAL_DATA_COLUMN_TERMS
            if any(f" {term} " in header for header in headers)
        ),
        None,
    )
