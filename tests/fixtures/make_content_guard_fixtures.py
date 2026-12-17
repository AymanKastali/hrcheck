"""Writes the made-up documents the content guard tests read: two it must reject, one it must pass.

The generated files are committed, so tests never run this. After changing the content, run
`uv run python tests/fixtures/make_content_guard_fixtures.py` and commit the three files.

- `payroll.pdf`: a payroll table listing people with their pay (rule 1).
- `payslip.docx`: a filled-in payslip (rule 2).
- `salary_band_policy.pdf`: a policy that talks about pay and holds a blank claim form; it passes.
"""

from pathlib import Path

import docx
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Flowable, PageBreak, Paragraph, SimpleDocTemplate, Table, TableStyle

FIXTURES = Path(__file__).parent
GRID = TableStyle([("GRID", (0, 0), (-1, -1), 0.5, "black")])

PAYROLL_TITLE = "Payroll run March 2026"
PAYROLL_INTRO = "This run covers all staff paid on 31 March 2026."
PAYROLL_TABLE = (
    ("Employee name", "Employee No.", "Department", "Base salary (EUR)", "Net pay (EUR)"),
    ("Jane Doe", "4471", "Finance", "4,200.00", "3,412.00"),
    ("John Roe", "4472", "Sales", "3,900.00", "3,180.50"),
)

PAYSLIP_TITLE = "Payslip March 2026"
PAYSLIP_PERSON_LINE = "Employee name: Jane Doe Employee ID: 4471"
PAYSLIP_TABLE = (
    ("Pay period", "March 2026", "Pay date", "2026-03-31"),
    ("Gross pay", "4,200.00", "Net pay", "3,412.00"),
    ("Date of birth", "1990-04-02", "IBAN", "DE89 3704 0044 0532 0130 00"),
)

POLICY_TITLE = "Salary band policy"
POLICY_SENTENCES = (
    "Overtime is paid at 1.25 times the hourly rate.",
    "Salary: see section 5 of the handbook.",
)
GRADE_TABLE = (
    ("Grade", "Minimum salary", "Maximum salary"),
    ("G1", "30,000", "40,000"),
    ("G2", "38,000", "52,000"),
    ("G3", "50,000", "70,000"),
)
OVERTIME_TABLE = (
    ("Employee group", "Overtime pay"),
    ("Managers", "Time off in lieu"),
    ("Other staff", "1.25 times the hourly rate"),
)
CLAIM_FORM_TITLE = "Overtime claim form"
CLAIM_FORM_LINES = ("Employee name: ________", "Employee ID: ________")
CLAIM_FORM_TABLE = (
    ("Employee name", "Date", "Hours", "Pay"),
    ("", "", "", ""),
    ("", "", "", ""),
)


def pdf_table(rows: tuple[tuple[str, ...], ...]) -> Table:
    return Table(rows, style=GRID, hAlign="LEFT", spaceBefore=6)


def write_pdf(path: Path, title: str, story: list[Flowable]) -> None:
    # invariant: no creation date or random ID, so unchanged content gives the same bytes.
    SimpleDocTemplate(str(path), title=title, invariant=True).build(story)


def write_payroll_pdf(path: Path) -> None:
    styles = getSampleStyleSheet()
    story: list[Flowable] = [
        Paragraph(PAYROLL_TITLE, styles["Title"]),
        Paragraph(PAYROLL_INTRO, styles["BodyText"]),
        PageBreak(),
        pdf_table(PAYROLL_TABLE),
    ]
    write_pdf(path, PAYROLL_TITLE, story)


def write_salary_band_policy_pdf(path: Path) -> None:
    styles = getSampleStyleSheet()
    story: list[Flowable] = [Paragraph(POLICY_TITLE, styles["Title"])]
    story += [Paragraph(sentence, styles["BodyText"]) for sentence in POLICY_SENTENCES]
    story += [pdf_table(GRADE_TABLE), pdf_table(OVERTIME_TABLE)]
    story.append(Paragraph(CLAIM_FORM_TITLE, styles["Heading1"]))
    story += [Paragraph(line, styles["BodyText"]) for line in CLAIM_FORM_LINES]
    story.append(pdf_table(CLAIM_FORM_TABLE))
    write_pdf(path, POLICY_TITLE, story)


def write_payslip_docx(path: Path) -> None:
    document = docx.Document()
    document.add_heading(PAYSLIP_TITLE, level=0)
    document.add_paragraph(PAYSLIP_PERSON_LINE)
    table = document.add_table(rows=len(PAYSLIP_TABLE), cols=len(PAYSLIP_TABLE[0]))
    table.style = "Table Grid"
    for row, values in zip(table.rows, PAYSLIP_TABLE, strict=True):
        for cell, value in zip(row.cells, values, strict=True):
            cell.text = value
    document.save(str(path))


if __name__ == "__main__":
    write_payroll_pdf(FIXTURES / "payroll.pdf")
    write_payslip_docx(FIXTURES / "payslip.docx")
    write_salary_band_policy_pdf(FIXTURES / "salary_band_policy.pdf")
