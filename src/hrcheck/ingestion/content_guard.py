"""Refuses documents that hold personal data, so HR records never enter the policy index.

The guard looks at a parsed document and rejects the whole file; it never cuts out the offending
part. Logs carry the rule and page only: document text, names and amounts must not reach them.
"""

import re
from typing import TYPE_CHECKING, NoReturn

import structlog
from docling_core.types.doc import ContentLayer, TableItem, TextItem

if TYPE_CHECKING:
    from collections.abc import Iterator

    from docling_core.types.doc import DoclingDocument, TableCell

PERSON_COLUMN_HEADERS = frozenset(
    {
        "name",
        "full name",
        "first name",
        "last name",
        "surname",
        "forename",
        "employee name",
        "employee id",
        "employee no",
        "employee number",
        "employee code",
        "staff id",
        "staff name",
        "staff number",
        "personnel number",
        "payroll number",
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
RECORD_LABELS = frozenset(
    {
        "name",
        "full name",
        "surname",
        "employee name",
        "employee id",
        "employee no",
        "employee number",
        "staff number",
        "payroll number",
        "date of birth",
        "national id",
        "social security number",
        "iban",
        "bank account",
        "gross pay",
        "net pay",
        "base salary",
        "salary",
    }
)
MIN_FILLED_RECORD_LABELS = 2
# Names, amounts and IDs are short; a longer value without a digit is a definition, not a record.
MAX_WORDS_IN_VALUE_WITHOUT_DIGIT = 4
PEOPLE_TABLE_RULE = "people_table"
FILLED_IN_RECORD_RULE = "filled_in_record"
PEOPLE_TABLE_REJECTION_PREFIX = "looks like a record about individual employees"
FILLED_IN_RECORD_REJECTION_PREFIX = "looks like a filled-in employee record"

# Underscores, dots, Word's dotted-leader ellipsis, hyphens, en and em dashes, and spaces.
PLACEHOLDER_CHARACTERS = "_.\u2026\\-\u2013\u2014\\s"


def _record_label_pattern() -> re.Pattern[str]:
    """Matches a record label followed by an optional unit and a colon ("Net pay (EUR):").

    Longest labels come first, so "employee name" is read as one label and not as "name". A label
    counts only at the start of the text or after whitespace.
    """
    longest_first = sorted(RECORD_LABELS, key=len, reverse=True)
    alternatives = "|".join(r"\W+".join(map(re.escape, label.split())) for label in longest_first)
    return re.compile(
        rf"(?:^|(?<=\s))(?P<label>{alternatives})\W*(?:\([^)]*\)\s*)?:", re.IGNORECASE
    )


TRAILING_PARENTHETICAL = re.compile(r"\s*\([^)]*\)\s*$")
PUNCTUATION_AND_UNDERSCORES = re.compile(r"[\W_]+")
PLACEHOLDER_ONLY = re.compile(rf"[{PLACEHOLDER_CHARACTERS}]*")
RECORD_LABEL_PATTERN = _record_label_pattern()
# The value of a field, up to the next field opener of any kind (a word or words and a colon).
# A placeholder may be followed by an opener of several words ("____ Date of signature:"); after
# words, only the last word before the colon opens the next field, so "Jane Doe Signature:" keeps
# "Jane Doe" as the value.
VALUE_BEFORE_NEXT_FIELD = re.compile(
    rf"[{PLACEHOLDER_CHARACTERS}]*(?=\s+[^\W\d_][^:]*:)|.*?(?=\s+[^\W\d_]+\s*:)|.*", re.DOTALL
)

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
            listed_terms = ", ".join(data_terms)
            _reject(
                PEOPLE_TABLE_RULE,
                f"{PEOPLE_TABLE_REJECTION_PREFIX}: {where} lists people with {listed_terms}",
                page,
            )

    record_labels = _filled_in_record_labels(document)
    if record_labels:
        _reject(
            FILLED_IN_RECORD_RULE,
            f"{FILLED_IN_RECORD_REJECTION_PREFIX} ({', '.join(record_labels)})",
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


def _filled_in_record_labels(document: DoclingDocument) -> list[str]:
    """The filled labels, in reading order, when the document reads as a filled-in record.

    None when fewer than two labels are filled, or when no filled value holds a digit: real records
    carry an amount, an ID, a date or an IBAN, while a payslip explanation does not.
    """
    filled_fields = _filled_fields(document)
    filled_labels = list(dict.fromkeys(label for label, _ in filled_fields))
    has_enough_labels = len(filled_labels) >= MIN_FILLED_RECORD_LABELS
    has_value_with_digit = any(_has_digit(value) for _, value in filled_fields)
    if has_enough_labels and has_value_with_digit:
        return filled_labels
    return []


def _filled_fields(document: DoclingDocument) -> list[tuple[str, str]]:
    """Every (label, value) pair whose value is filled, in reading order."""
    filled_fields: list[tuple[str, str]] = []
    # Every layer, so page headers and footers are read: payslips often put the name there.
    for item, _ in document.iterate_items(included_content_layers=set(ContentLayer)):
        if isinstance(item, TableItem):
            labelled_values = _labelled_values_of_table(item)
        elif isinstance(item, TextItem):
            labelled_values = _labelled_values_of_text(item.text)
        else:
            continue
        for label, value in labelled_values:
            if _is_filled(value):
                filled_fields.append((label, value))
    return filled_fields


def _is_filled(value: str) -> bool:
    """True for a record entry: not blank, not a label, and holding a digit or only a few words."""
    is_a_label = _normalised(value) in RECORD_LABELS
    if _is_blank(value) or is_a_label:
        return False
    is_short = len(value.split()) <= MAX_WORDS_IN_VALUE_WITHOUT_DIGIT
    return _has_digit(value) or is_short


def _has_digit(value: str) -> bool:
    return any(character.isdigit() for character in value)


def _labelled_values_of_text(text: str) -> Iterator[tuple[str, str]]:
    """The (label, value) pairs of a text that starts with a label; none otherwise."""
    stripped = text.strip()
    labels = list(RECORD_LABEL_PATTERN.finditer(stripped))
    if not labels or labels[0].start() != 0:
        return
    value_ends = [label.start() for label in labels[1:]] + [len(stripped)]
    for label, value_end in zip(labels, value_ends, strict=True):
        yield (
            _normalised(label["label"]),
            _value_before_next_field(stripped[label.end() : value_end]),
        )


def _value_before_next_field(text_after_label: str) -> str:
    value = VALUE_BEFORE_NEXT_FIELD.match(text_after_label.strip())
    return value.group() if value else ""


def _labelled_values_of_table(table: TableItem) -> Iterator[tuple[str, str]]:
    """The (label, value) pairs of cells holding a whole field or a label beside its value.

    A multi-row table's header row is skipped: its titles ("Employee name | Date") are not labels.
    """
    grid = table.data.grid
    rows = grid[_header_row_count(grid) :] if len(grid) > 1 else grid
    for row in rows:
        for position, cell in enumerate(row):
            yield from _labelled_values_of_text(cell.text)
            yield from _label_beside_its_value(row, position)


def _label_beside_its_value(row: list[TableCell], position: int) -> Iterator[tuple[str, str]]:
    """The cell's label and the text of the cell on its right; nothing when the cell is no label."""
    cell = row[position]
    label = _normalised(cell.text)
    if label not in RECORD_LABELS:
        return
    # A cell spanning several columns appears once per column; skip its repeats.
    value_cell = next((other for other in row[position + 1 :] if other is not cell), None)
    if value_cell is not None:
        yield label, value_cell.text
