"""Writes the made-up employee handbook used by the parsing tests, as a text PDF and a DOCX.

The generated files are committed, so tests never run this. After changing the content, run
`uv run python tests/fixtures/make_handbook.py` and commit both files.

Headings carry their numbers ("3.1 Annual leave") as real handbooks do; each top-level chapter
starts on a new page, so the PDF has several pages to cite.
"""

from dataclasses import dataclass
from pathlib import Path

import docx
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Table, TableStyle

FIXTURES = Path(__file__).parent
TITLE = "Example Corp Employee Handbook"


@dataclass(frozen=True)
class Section:
    heading: str
    level: int
    text: str = ""
    table: tuple[tuple[str, ...], ...] = ()


HANDBOOK = (
    Section("1 Introduction", 1),
    Section(
        "1.1 About this handbook",
        2,
        "This handbook sets out the policies that apply to everyone who works for Example Corp. "
        "Where a separate policy covers a topic in more detail, that policy takes precedence.",
    ),
    Section(
        "1.2 Who this handbook covers",
        2,
        "The handbook covers full-time and part-time employees. Contractors follow the terms "
        "of their own agreements unless a section says otherwise.",
    ),
    Section("2 Working hours", 1),
    Section(
        "2.1 Standard hours",
        2,
        "The standard working week is 40 hours, Monday to Friday, with a one-hour unpaid "
        "lunch break each day. Core hours are 10:00 to 15:00.",
    ),
    Section(
        "2.2 Overtime",
        2,
        "Overtime must be approved in advance by your manager. Approved overtime is paid "
        "at 1.25 times the normal hourly rate, or taken as time off in lieu within three months.",
    ),
    Section("3 Leave", 1),
    Section(
        "3.1 Annual leave",
        2,
        "The leave year runs from 1 January to 31 December. Annual leave grows with length of "
        "service as shown below. Up to five unused days may be carried into the next year.",
        (
            ("Years of service", "Days of annual leave"),
            ("Less than 2", "22"),
            ("2 to 5", "25"),
            ("More than 5", "28"),
        ),
    ),
    Section(
        "3.2 Sick leave",
        2,
        "Tell your manager before 10:00 on the first day of absence. A medical certificate "
        "is required for absences longer than two consecutive working days.",
    ),
    Section(
        "3.3 Parental leave",
        2,
        "Birth parents receive 16 weeks of paid parental leave. Other parents receive 4 weeks "
        "of paid parental leave, to be taken within the first year.",
    ),
    Section("4 Remote work", 1),
    Section(
        "4.1 Eligibility",
        2,
        "Employees who have completed their probation period may work remotely up to two "
        "days a week, with their manager's agreement.",
    ),
    Section(
        "4.2 Equipment",
        2,
        "Example Corp provides a laptop and a monitor. Home internet costs are not reimbursed.",
    ),
)


def starts_new_page(section: Section) -> bool:
    is_chapter = section.level == 1
    return is_chapter and section is not HANDBOOK[0]


def write_pdf(path: Path) -> None:
    styles = getSampleStyleSheet()
    story: list = [Paragraph(TITLE, styles["Title"])]
    for section in HANDBOOK:
        if starts_new_page(section):
            story.append(PageBreak())
        story.append(Paragraph(section.heading, styles[f"Heading{section.level}"]))
        if section.text:
            story.append(Paragraph(section.text, styles["BodyText"]))
        if section.table:
            grid = TableStyle([("GRID", (0, 0), (-1, -1), 0.5, "black")])
            story.append(Table(section.table, style=grid, hAlign="LEFT", spaceBefore=6))
    # invariant: no creation date or random ID, so unchanged content gives the same bytes.
    SimpleDocTemplate(str(path), title=TITLE, invariant=True).build(story)


def write_docx(path: Path) -> None:
    document = docx.Document()
    document.add_heading(TITLE, level=0)
    for section in HANDBOOK:
        if starts_new_page(section):
            document.add_page_break()
        document.add_heading(section.heading, level=section.level)
        if section.text:
            document.add_paragraph(section.text)
        if section.table:
            table = document.add_table(rows=len(section.table), cols=len(section.table[0]))
            table.style = "Table Grid"
            for row, values in zip(table.rows, section.table, strict=True):
                for cell, value in zip(row.cells, values, strict=True):
                    cell.text = value
    document.save(str(path))


if __name__ == "__main__":
    write_pdf(FIXTURES / "handbook.pdf")
    write_docx(FIXTURES / "handbook.docx")
