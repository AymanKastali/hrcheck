from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from docling_core.types.doc import (
    BoundingBox,
    ContentLayer,
    DocItemLabel,
    DoclingDocument,
    ProvenanceItem,
    TableCell,
    TableData,
)
from structlog.testing import capture_logs

from hrcheck.ingestion.content_guard import ForbiddenContentError, reject_forbidden_content
from hrcheck.ingestion.parsing import parse_document

if TYPE_CHECKING:
    from collections.abc import Callable

FIXTURES = Path(__file__).parent.parent / "fixtures"
FIXTURE_NAMES_AND_AMOUNTS = (
    "Jane Doe",
    "John Roe",
    "4471",
    "4,200.00",
    "3,412.00",
    "1990-04-02",
    "DE89",
)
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
    """One table whose cells carry no header marking, as Docling reads many PDF tables."""
    return _a_table_document(rows, marked_header_rows=0, page=page)


def a_table_with_marked_header(
    *rows: tuple[str, ...], header_rows: int = 1, page: int | None = None
) -> DoclingDocument:
    """One table whose first `header_rows` rows have their cells marked as column headers."""
    return _a_table_document(rows, marked_header_rows=header_rows, page=page)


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


def a_document_with_texts(*texts: str) -> DoclingDocument:
    return with_texts_added(DoclingDocument(name="policy"), *texts)


def with_texts_added(document: DoclingDocument, *texts: str) -> DoclingDocument:
    for text in texts:
        document.add_text(label=DocItemLabel.TEXT, text=text)
    return document


def rejection_message(document: DoclingDocument) -> str:
    with pytest.raises(ForbiddenContentError) as rejection:
        reject_forbidden_content(document)
    return str(rejection.value)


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


@pytest.mark.parametrize(
    "rows",
    [
        (("Pay element", "Employee", "Employer"), ("Pension", "5%", "3%")),
        (("Social security", "Employee", "Employer"), ("Rate", "7.65%", "7.65%")),
    ],
)
def test_contribution_tables_naming_employee_as_payer_pass(
    rows: tuple[tuple[str, ...], ...],
) -> None:
    reject_forbidden_content(a_table(*rows))


def test_table_listing_first_and_last_names_with_pay_is_rejected() -> None:
    document = a_table(
        ("First name", "Last name", "Department", "Gross pay"),
        ("Jane", "Doe", "Finance", "4,200.00"),
    )

    assert rejection_message(document) == (
        "looks like a record about individual employees: a table lists people with pay"
    )


def test_table_listing_surnames_with_salary_is_rejected() -> None:
    document = a_table(("Surname", "Salary"), ("Doe", "3,000"))

    assert rejection_message(document) == (
        "looks like a record about individual employees: a table lists people with salary"
    )


def test_every_marked_header_row_is_read_as_header() -> None:
    document = a_table_with_marked_header(
        ("Staff", "Monthly"), ("Employee name", "Net pay"), ("Jane Doe", "3,412.00"), header_rows=2
    )

    assert rejection_message(document) == (
        "looks like a record about individual employees: a table lists people with pay"
    )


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


SECTION_5_POINTER = "Salary: see section 5"


def test_one_filled_label_passes() -> None:
    reject_forbidden_content(a_document_with_texts(SECTION_5_POINTER))


def test_two_filled_labels_are_rejected() -> None:
    document = a_document_with_texts("Employee name: Jane Doe", "Net pay: 3,412.00")

    assert (
        rejection_message(document)
        == "looks like a filled-in employee record (employee name, net pay)"
    )


def test_two_labels_in_one_text_item_are_rejected() -> None:
    document = a_document_with_texts("Employee name: Jane Doe Employee ID: 4471")

    assert (
        rejection_message(document)
        == "looks like a filled-in employee record (employee name, employee id)"
    )


def test_single_row_label_value_table_is_rejected() -> None:
    document = a_table_with_marked_header(("Employee name", "Jane Doe", "Net pay", "3,412.00"))

    assert (
        rejection_message(document)
        == "looks like a filled-in employee record (employee name, net pay)"
    )


def test_label_value_rows_below_the_header_are_read() -> None:
    document = a_table(
        ("Pay period", "March 2026"), ("Gross pay", "4,200.00"), ("Net pay", "3,412.00")
    )

    assert (
        rejection_message(document) == "looks like a filled-in employee record (gross pay, net pay)"
    )


def test_blank_labels_pass() -> None:
    reject_forbidden_content(a_document_with_texts("Employee name: ________ Employee ID: ____"))
    reject_forbidden_content(a_table(("Net pay", "", "Base salary", ".....")))


def test_text_not_starting_with_a_label_counts_for_nothing() -> None:
    reject_forbidden_content(
        a_document_with_texts("Please state your salary: 3,000", "Net pay: 3,412.00")
    )


def test_blank_table_form_header_is_not_read_as_labels() -> None:
    form = a_table(("Employee name", "Date", "Hours", "Pay"), ("", "", "", ""), ("", "", "", ""))

    reject_forbidden_content(with_texts_added(form, SECTION_5_POINTER))


def test_contacts_table_header_is_not_read_as_labels() -> None:
    contacts = a_table(
        ("Name", "Role"), ("Jane Doe", "HR manager"), ("John Roe", "Payroll officer")
    )

    reject_forbidden_content(with_texts_added(contacts, SECTION_5_POINTER))


def test_label_spelling_variants_match() -> None:
    document = a_document_with_texts("EMPLOYEE NO.: 4471", "Net pay (EUR): 3,412.00")

    assert (
        rejection_message(document)
        == "looks like a filled-in employee record (employee no, net pay)"
    )


def test_repeated_label_counts_once() -> None:
    reject_forbidden_content(a_document_with_texts("Name: Jane Doe", "Name: John Roe"))


def test_label_in_last_column_has_no_value() -> None:
    notes = a_table(("Notes", "Employee name"))

    reject_forbidden_content(with_texts_added(notes, "Net pay: 3,412.00"))


def test_record_rejection_is_logged_without_document_text() -> None:
    document = a_document_with_texts("Employee name: Jane Doe", "Net pay: 3,412.00")

    with capture_logs() as events, pytest.raises(ForbiddenContentError):
        reject_forbidden_content(document)

    assert events == [
        {"event": "document rejected", "log_level": "warning", "rule": "filled_in_record"}
    ]


def test_spanning_label_is_not_its_own_value() -> None:
    cells = [
        a_cell("Net pay", 0, 0, 1, is_header=False),
        a_cell("", 0, 2, 2, is_header=False),
    ]
    spanning_label = a_document_with_table(cells, rows=1, columns=3, page=None)

    reject_forbidden_content(with_texts_added(spanning_label, "Employee name: Jane Doe"))


def test_value_after_a_spanning_label_is_read() -> None:
    cells = [
        a_cell("Net pay", 0, 0, 1, is_header=False),
        a_cell("3,412.00", 0, 2, 2, is_header=False),
    ]
    spanning_label = a_document_with_table(cells, rows=1, columns=3, page=None)
    document = with_texts_added(spanning_label, "Employee name: Jane Doe")

    assert (
        rejection_message(document)
        == "looks like a filled-in employee record (net pay, employee name)"
    )


DOTTED_LEADER = "\u2026" * 4
EN_DASHES = "\u2013" * 3
EM_DASHES = "\u2014" * 3


@pytest.mark.parametrize("placeholder", [DOTTED_LEADER, EN_DASHES, EM_DASHES])
def test_dotted_leader_and_dash_placeholders_are_blank(placeholder: str) -> None:
    reject_forbidden_content(
        a_document_with_texts(f"Employee name: {placeholder}", f"Employee ID: {placeholder}")
    )


def test_value_ends_at_the_next_field_of_any_kind() -> None:
    form = a_document_with_texts(
        "Name: ________ Signature: ________", "Employee ID: ________ Department: ________"
    )

    reject_forbidden_content(form)


def test_value_ends_before_a_field_named_by_several_words() -> None:
    form = a_document_with_texts("Name: ________ Date of signature: ________", "Net pay: 3,412.00")

    reject_forbidden_content(form)


def test_name_before_an_unknown_field_is_still_a_value() -> None:
    document = a_document_with_texts("Name: Jane Doe Signature: ________", "Net pay: 3,412.00")

    assert rejection_message(document) == "looks like a filled-in employee record (name, net pay)"


def test_label_next_to_a_label_is_not_a_value() -> None:
    reject_forbidden_content(a_table(("Employee name", "Employee ID", "Net pay")))


def test_payslip_explanations_pass() -> None:
    reject_forbidden_content(
        a_document_with_texts(
            "Gross pay: your pay before deductions.",
            "Net pay: the amount paid into your account.",
        )
    )


def test_payslip_explanation_table_passes() -> None:
    reject_forbidden_content(
        a_table(
            ("Item", "Meaning"),
            ("Gross pay", "Pay before deductions"),
            ("Net pay", "Pay after deductions"),
        )
    )


def test_record_without_any_digit_passes() -> None:
    reject_forbidden_content(a_document_with_texts("Name: Jane Doe", "Surname: Doe"))


def test_short_value_without_a_digit_is_filled() -> None:
    # four words, the most a value without a digit may have
    document = a_document_with_texts("Name: Maria de la Cruz", "Employee ID: 4471")

    assert (
        rejection_message(document) == "looks like a filled-in employee record (name, employee id)"
    )


def test_long_value_with_a_digit_is_filled() -> None:
    document = a_document_with_texts("Name: Jane Doe", "Bank account: DE89 3704 0044 0532 0130 00")

    assert (
        rejection_message(document) == "looks like a filled-in employee record (name, bank account)"
    )


def test_table_cells_holding_whole_fields_are_rejected() -> None:
    document = a_table(("Employee name: Jane Doe", "Net pay: 3,412.00"))

    assert (
        rejection_message(document)
        == "looks like a filled-in employee record (employee name, net pay)"
    )


def test_fields_in_the_page_header_are_read() -> None:
    document = DoclingDocument(name="payslip")
    document.add_text(
        label=DocItemLabel.PAGE_HEADER,
        text="Employee name: Jane Doe Employee ID: 4471",
        content_layer=ContentLayer.FURNITURE,
    )
    with_texts_added(document, "Net pay: 3,412.00")

    assert rejection_message(document) == (
        "looks like a filled-in employee record (employee name, employee id, net pay)"
    )


def test_surname_and_payroll_number_are_labels() -> None:
    document = a_document_with_texts("Surname: Doe", "Payroll number: 4471")

    assert (
        rejection_message(document)
        == "looks like a filled-in employee record (surname, payroll number)"
    )


@pytest.fixture(scope="module")
def parsed_fixtures() -> dict[str, DoclingDocument]:
    names = [
        "payroll.pdf",
        "payslip.docx",
        "handbook.pdf",
        "handbook.docx",
        "salary_band_policy.pdf",
    ]
    return {name: parse_document(FIXTURES / name) for name in names}


def test_payroll_table_is_rejected_with_its_page(
    parsed_fixtures: dict[str, DoclingDocument],
) -> None:
    assert rejection_message(parsed_fixtures["payroll.pdf"]) == (
        "looks like a record about individual employees: "
        "a table on page 2 lists people with salary, pay"
    )


def test_filled_in_payslip_is_rejected_with_its_labels(
    parsed_fixtures: dict[str, DoclingDocument],
) -> None:
    assert rejection_message(parsed_fixtures["payslip.docx"]) == (
        "looks like a filled-in employee record "
        "(employee name, employee id, gross pay, net pay, date of birth, iban)"
    )


@pytest.mark.parametrize("fixture", ["handbook.pdf", "handbook.docx", "salary_band_policy.pdf"])
def test_policy_documents_pass(fixture: str, parsed_fixtures: dict[str, DoclingDocument]) -> None:
    reject_forbidden_content(parsed_fixtures[fixture])


@pytest.mark.parametrize("fixture", ["payroll.pdf", "payslip.docx"])
def test_rejection_never_shows_names_or_amounts(
    fixture: str, parsed_fixtures: dict[str, DoclingDocument]
) -> None:
    with capture_logs() as events:
        message = rejection_message(parsed_fixtures[fixture])

    shown = f"{message} {events}"
    assert not [text for text in FIXTURE_NAMES_AND_AMOUNTS if text in shown]
