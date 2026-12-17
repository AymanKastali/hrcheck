# 2.4 Forbidden-content guard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `reject_forbidden_content(document)` raises `ForbiddenContentError` with a plain reason when a parsed `DoclingDocument` looks like a record about individual people (a people table, or a filled-in record), and lets policy documents pass untouched.

**Architecture:** One module, `src/hrcheck/ingestion/content_guard.py`, in the `ingestion` layer. Two deterministic rules read the Docling tree (tables through `TableData.grid`, text through `TextItem.text`), never change it, and the first one that fires is logged and raised. Term lists are module constants grouped by rule.

**Tech Stack:** Python 3.14, docling-core 2.110.0 (`DoclingDocument`, `TableItem`, `TableData`, `TableCell`, `TextItem`), `re`, structlog, pytest; fixtures written with reportlab and python-docx (already dev dependencies).

**Spec:** `docs/superpowers/specs/2026-12-17-content-guard-design.md` (approved; do not change it).

## Global Constraints

- Branch `2.4-content-guard` from `main`; the owner commits the spec and this plan there first.
- Clean code: intention-revealing names a newcomer understands without Docling jargon, small focused functions, no duplication, no dead or speculative code. Load the `clean-code` skill before writing `src/` code.
- Production-ready: no document text, names or amounts in log lines or error messages; errors surfaced (raised, not swallowed); every behaviour covered by a test.
- No new dependencies, no `Settings` change: term lists are code constants, not settings (spec).
- Error message copy, verbatim from the spec:
  - rule 1: `looks like a record about individual employees: a table on page {n} lists people with {terms}`; without a page (DOCX): `looks like a record about individual employees: a table lists people with {terms}`.
  - rule 2: `looks like a filled-in employee record ({labels})`.
- Log: exactly one `logger.warning("document rejected", rule=..., page=...)` per rejection; `rule` is `"people_table"` or `"filled_in_record"`; `page` is passed only when known. A passing document logs nothing.
- TDD per task: failing test, run, implement, run.
- Review before commit, never after: run the `clean-code-reviewer` agent on the staged change, fix its findings, then commit. Commit messages follow the repo style (`2.4: ...`) and end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- `make lint` (prek: ruff ALL, ty, import-linter, pytest) passes before the branch is done.
- No pushing, PRs or merging in this plan: the coordinator handles the branch and PR flow (never merge without the owner's explicit command, CLAUDE.local.md).

## Verified in docling-core 2.110.0 (installed)

- `DoclingDocument.tables: list[TableItem]`; `TableItem.data: TableData`; `TableItem.prov: list[ProvenanceItem]`, each with `.page_no` (empty for DOCX and for in-memory items added without `prov`).
- `TableData(num_rows=0, num_cols=N)`, `.add_row(row: list[str])` (cells it creates have `column_header=False`), `.table_cells: list[TableCell]`, `.grid -> list[list[TableCell]]` (dense; a spanning cell is the **same object** at every position it covers; gaps are new cells with `text=""`).
- `TableCell` fields: `text`, `start_row_offset_idx`, `end_row_offset_idx`, `start_col_offset_idx`, `end_col_offset_idx`, `row_span` (default 1), `col_span`, `column_header` (default `False`), `row_header`, `row_section`, `fillable`, `bbox`.
- `DoclingDocument.add_table(data, caption=None, prov=None, ...)`, `add_text(label, text, orig=None, prov=None, ...)`, `add_heading(text, level=1, prov=...)`.
- `DoclingDocument.texts` items (`TitleItem`, `SectionHeaderItem`, `ListItem`, `CodeItem`, `FormulaItem`, ...) are all subclasses of `TextItem`. `iterate_items()` yields `(item, level)` in reading order, `TextItem`s and `TableItem`s mixed.
- Probe with Docling 2.159.0 (throwaway script): a reportlab payroll table (plain `GRID` style or bold shaded first row) parsed with its whole first row `column_header=True`; the handbook PDF's leave table has **no** marks; DOCX tables mark the first row, **including a label | value payslip table** (`Gross pay | 4,200.00 | Net pay | 3,412.00` all `True`). A DOCX paragraph `Employee name: Jane Doe Employee ID: 4471` stays one `TextItem`. So the "no marks → first row" fallback is needed. Because DOCX marks a payslip table's first row too, rule 2 skips the header row only in tables with more than one row (spec), and a single-row label | value table is still read.

## Review Focus

1. A payroll export with a grouped header ("Pay" spanning Gross | Net) → the spanned columns count as data columns → `test_spanning_header_covers_every_column_it_spans` (Task 1).
2. A people list where no single row fills both columns (names with blank pay, or pay with blank name) → passes → `test_row_must_fill_both_columns` (Task 1).
3. Real-world label spelling ("EMPLOYEE NO.:", "Net pay (EUR):") → still matches → `test_label_spelling_variants_match` (Task 2).
4. The same label filled twice ("Name: ..." on two lines of a contact list) → counts once → `test_repeated_label_counts_once` (Task 2).
5. A label cell in a table's last column (no right neighbour) → not counted, no crash → `test_label_in_last_column_has_no_value` (Task 2).

---

### Task 1: Error, normalisation and rule 1 (people table)

**Files:**
- Create: `src/hrcheck/ingestion/content_guard.py`
- Test: `tests/ingestion/test_content_guard.py`

**Interfaces:**
- Produces: `ForbiddenContentError(ValueError)`; `reject_forbidden_content(document: DoclingDocument) -> None`. Task 2 adds rule 2 inside the same function; Tasks 3–4 call only these two names.
- Produces (module-private, reused by Task 2): `_normalised(text: str) -> str`, `_is_blank(text: str) -> bool`, `_header_row_count(grid: list[list[TableCell]]) -> int` (rows up to and including the last row with a marked header cell; 1 when none is marked), `_reject(rule: str, reason: str, page: int | None = None) -> NoReturn` (logs, then raises).

- [ ] **Step 1: Write the failing tests.** Test helpers:

```python
def on_page(page_no: int) -> ProvenanceItem: ...  # as in test_splitting.py
def a_table(*rows: tuple[str, ...], header_marked: bool = False, page: int | None = None) -> DoclingDocument:
    """One table; with header_marked, row 0's cells get column_header=True (built as TableCells)."""
def a_document_with_texts(*texts: str) -> DoclingDocument:  # Task 2 uses it
```

Tests (expected outcome in the comment):

```python
def test_forbidden_content_error_is_a_value_error() -> None:
    assert issubclass(ForbiddenContentError, ValueError)

def test_person_column_alone_passes()   # ("Employee name", "Department"), ("Jane Doe", "Finance")
def test_data_column_alone_passes()     # ("Grade", "Base salary"), ("G1", "3,000.00")

@pytest.mark.parametrize("header", [("Employee group", "Overtime pay"), ("Grade name", "Minimum salary")])
def test_policy_tables_pass(header)     # header + one filled row

@pytest.mark.parametrize("header_marked", [True, False])
def test_filled_people_table_is_rejected(header_marked: bool) -> None:
    document = a_table(("Employee No.", "Base salary"), ("4471", "3,412.00"),
                       header_marked=header_marked, page=3)
    with pytest.raises(ForbiddenContentError) as rejection:
        reject_forbidden_content(document)
    assert str(rejection.value) == (
        "looks like a record about individual employees: a table on page 3 lists people with salary")

def test_table_without_page_names_no_page()   # same table, page=None → "...: a table lists people with salary"
def test_blank_people_table_passes()          # same header, rows ("____", "...."), ("", " - ")
def test_row_must_fill_both_columns()         # ("Name", "Net pay"), ("Jane Doe", ""), ("", "3,412.00") → passes
def test_spanning_header_covers_every_column_it_spans()
    # header row (marked): "Employee name" | "Pay (EUR)" spanning cols 1-2 (one TableCell, col_span=2);
    # body: "Jane Doe" | "" | "3,412.00" → rejected, "lists people with pay"
def test_rejection_is_logged_without_document_text() -> None:
    # capture_logs() == [{"event": "document rejected", "log_level": "warning",
    #                     "rule": "people_table", "page": 3}]; "Jane Doe"/"3,412.00" not in str(events)
def test_passing_document_logs_nothing()      # capture_logs() == []
def test_document_is_not_changed()            # document.model_dump() equal before and after a rejection
```

- [ ] **Step 2:** `uv run pytest tests/ingestion/test_content_guard.py -v` → fails (`ModuleNotFoundError`).

- [ ] **Step 3: Implement** in `content_guard.py` (module docstring: why the guard exists and that it rejects whole files; no document text in logs):

```python
PERSON_COLUMN_HEADERS = frozenset({"name", "full name", "employee", "employee name", "employee id",
    "employee no", "employee number", "staff id", "staff number", "personnel number"})
# Order decides which term a column is reported by ("net pay" → "pay").
PERSONAL_DATA_COLUMN_TERMS = ("salary", "pay", "gross", "net", "wage", "bonus", "compensation",
    "rating", "performance", "disciplinary", "birth", "national id", "social security", "iban",
    "bank account")
```

  - `_normalised`: lower case; drop a trailing parenthetical (`\s*\([^)]*\)\s*$`); punctuation and `_` → space; collapse spaces; strip. Checked: "Net pay (EUR)" → "net pay", "Employee No." → "employee no", "Annual bonus %" → "annual bonus", "Date of birth:" → "date of birth".
  - `_is_blank`: `re.fullmatch(r"[_.\-\s]*", text)` (spec: only underscores, dots, dashes or spaces).
  - Whole-word "contains": `f" {term} " in f" {header} "` on normalised text.
  - Header rows: the first `_header_row_count(grid)` grid rows; body rows: the rest. A column is a person column when one of its header cells normalises to a `PERSON_COLUMN_HEADERS` member; a data column (reported by the first matching term) when one of its header cells contains a `PERSONAL_DATA_COLUMN_TERMS` term. Reading through `grid` makes spanning header cells cover every column they span.
  - The table is rejected when some body row is non-blank in at least one person column **and** at least one data column. `{terms}`: the distinct reported terms of the data columns, in column order, joined with `", "`. Page: `table.prov[0].page_no` when `prov` is non-empty.
  - `reject_forbidden_content` checks `document.tables` in order and calls `_reject("people_table", reason, page)` on the first hit.

- [ ] **Step 4:** `uv run pytest tests/ingestion/test_content_guard.py -v` → all pass; `uv run ruff check && uv run ty check` clean.

- [ ] **Step 5:** Stage, run `clean-code-reviewer` on the staged change, fix, commit `2.4: reject tables that list people with their pay or personal data`.

### Task 2: Rule 2 (filled-in record)

**Files:**
- Modify: `src/hrcheck/ingestion/content_guard.py`
- Test: `tests/ingestion/test_content_guard.py`

**Interfaces:**
- Consumes: `_normalised`, `_is_blank`, `_header_row_count`, `_reject`, test helpers `a_table`, `a_document_with_texts` (Task 1).
- Produces: no new public names; `reject_forbidden_content` now runs rule 1, then rule 2.

- [ ] **Step 1: Write the failing tests:**

```python
def test_one_filled_label_passes()                # "Salary: see section 5"
def test_two_filled_labels_are_rejected() -> None:
    document = a_document_with_texts("Employee name: Jane Doe", "Net pay: 3,412.00")
    with pytest.raises(ForbiddenContentError) as rejection:
        reject_forbidden_content(document)
    assert str(rejection.value) == "looks like a filled-in employee record (employee name, net pay)"
def test_two_labels_in_one_text_item_are_rejected()  # "Employee name: Jane Doe Employee ID: 4471"
                                                     # → "(employee name, employee id)"
def test_single_row_label_value_table_is_rejected()  # a_table(("Employee name", "Jane Doe", "Net pay", "3,412.00"),
                                                  #   header_marked=True)  — as DOCX marks it → "(employee name, net pay)"
def test_label_value_rows_below_the_header_are_read()  # a_table(("Pay period", "March 2026"),
                                                  #   ("Gross pay", "4,200.00"), ("Net pay", "3,412.00")) → "(gross pay, net pay)"
def test_blank_labels_pass()                      # "Employee name: ________ Employee ID: ____" and
                                                  # a_table(("Net pay", "", "Base salary", "....."))
def test_text_not_starting_with_a_label_counts_for_nothing()
                                                  # "Please state your salary: 3,000", "Net pay: 3,412.00" → passes
def test_blank_table_form_header_is_not_read_as_labels()
    # a_table(("Employee name", "Date", "Hours", "Pay"), ("", "", "", ""), ("", "", "", ""))
    # + "Salary: see section 5" → passes
def test_contacts_table_header_is_not_read_as_labels()
    # a_table(("Name", "Role"), ("Jane Doe", "HR manager"), ("John Roe", "Payroll officer"))
    # + "Salary: see section 5" → passes
def test_label_spelling_variants_match()          # "EMPLOYEE NO.: 4471", "Net pay (EUR): 3,412.00"
                                                  # → "(employee no, net pay)"
def test_repeated_label_counts_once()             # "Name: Jane Doe", "Name: John Roe" → passes
def test_label_in_last_column_has_no_value()      # a_table(("Notes", "Employee name")) + "Net pay: 3,412.00" → passes
def test_record_rejection_is_logged_without_document_text()
    # capture_logs() == [{"event": "document rejected", "log_level": "warning", "rule": "filled_in_record"}]
```

- [ ] **Step 2:** `uv run pytest tests/ingestion/test_content_guard.py -v` → the rejecting rule-2 tests fail (the passing ones may already pass; they guard against over-matching).

- [ ] **Step 3: Implement.**

```python
RECORD_LABELS = frozenset({"name", "full name", "employee name", "employee id", "employee no",
    "employee number", "staff number", "date of birth", "national id", "social security number",
    "iban", "bank account", "gross pay", "net pay", "base salary", "salary"})
MIN_FILLED_RECORD_LABELS = 2
```

  - Text fields: one compiled pattern, labels longest first, words joined by `\W+`, a label only at the item start or after whitespace, optional `.`/parenthetical before the colon (prototyped; matches every example above):

```python
_LABEL_ALTERNATIVES = "|".join(
    r"\W+".join(map(re.escape, label.split())) for label in sorted(RECORD_LABELS, key=len, reverse=True))
RECORD_LABEL_PATTERN = re.compile(
    rf"(?:^|(?<=\s))(?P<label>{_LABEL_ALTERNATIVES})\W*(?:\([^)]*\)\s*)?:", re.IGNORECASE)
```

  Each match opens a field whose value runs to the next match or the end of the (stripped) item. **An item is read only when the first match is at position 0** (spec: the item starts with a label), so "Please state your salary: 3,000" has no fields. Label name = `_normalised(match["label"])`.
  - Table fields: in a table with more than one row, skip the first `_header_row_count(grid)` rows (the header row rule 1 uses); a single-row table is read whole. Each remaining grid cell whose `_normalised` text is in `RECORD_LABELS` takes as its value the next cell to its right in the same grid row that is a different object (`is not`); none in the last column.
  - Walk `document.iterate_items()` (reading order); collect distinct labels with a non-blank value, in first-seen order. At `MIN_FILLED_RECORD_LABELS` or more: `_reject("filled_in_record", f"looks like a filled-in employee record ({', '.join(labels)})")`.

- [ ] **Step 4:** Tests pass; ruff and ty clean.

- [ ] **Step 5:** Stage, `clean-code-reviewer`, fix, commit `2.4: reject filled-in employee records`.

### Task 3: Fixture documents

**Files:**
- Create: `tests/fixtures/make_content_guard_fixtures.py` (same shape as `make_handbook.py`: docstring with the regenerate command, `invariant=True` for byte-stable PDFs, `if __name__ == "__main__":` writes all three)
- Create (generated, committed): `tests/fixtures/payroll.pdf`, `tests/fixtures/payslip.docx`, `tests/fixtures/salary_band_policy.pdf`
- Test: `tests/ingestion/test_content_guard.py`

**Interfaces:**
- Consumes: `parse_document` (2.2), `reject_forbidden_content`, `ForbiddenContentError`.

Fixture content (all made up):
- `payroll.pdf`: page 1 title "Payroll run March 2026" and one sentence; page break; page 2 table `Employee name | Employee No. | Department | Base salary (EUR) | Net pay (EUR)` with rows `Jane Doe | 4471 | Finance | 4,200.00 | 3,412.00` and `John Roe | 4472 | Sales | 3,900.00 | 3,180.50`.
- `payslip.docx`: title "Payslip March 2026"; paragraph `Employee name: Jane Doe Employee ID: 4471`; table `Pay period | March 2026 | Pay date | 2026-03-31` / `Gross pay | 4,200.00 | Net pay | 3,412.00` / `Date of birth | 1990-04-02 | IBAN | DE89 3704 0044 0532 0130 00`. DOCX marks the first row as a header, so rule 2 skips it and rule 1 finds no person column there; the label rows sit below it, as on real payslips.
- `salary_band_policy.pdf`: heading, a sentence on pay ("Overtime is paid at 1.25 times the hourly rate.") and the line "Salary: see section 5 of the handbook."; table `Grade | Minimum salary | Maximum salary` with three grades; table `Employee group | Overtime pay` with two rows; appendix "Overtime claim form" with lines `Employee name: ________` and `Employee ID: ________`, and an empty-rowed table `Employee name | Date | Hours | Pay`. The `Salary:` line plus this form's header is the case the skipped header row exists for: the fixture must pass.

- [ ] **Step 1: Write the failing tests** (each fixture parsed once per module):

```python
FIXTURE_NAMES_AND_AMOUNTS = ("Jane Doe", "John Roe", "4471", "4,200.00", "3,412.00", "1990-04-02", "DE89")

def test_payroll_table_is_rejected_with_its_page()  # message == "looks like a record about individual
                                                    # employees: a table on page 2 lists people with salary, pay"
def test_filled_in_payslip_is_rejected_with_its_labels()
    # message == "looks like a filled-in employee record (employee name, employee id, gross pay, net pay,
    #            date of birth, iban)"
@pytest.mark.parametrize("fixture", ["handbook.pdf", "handbook.docx", "salary_band_policy.pdf"])
def test_policy_documents_pass(fixture)
@pytest.mark.parametrize("fixture", ["payroll.pdf", "payslip.docx"])
def test_rejection_never_shows_names_or_amounts(fixture)
    # none of FIXTURE_NAMES_AND_AMOUNTS in str(error) or str(capture_logs events)
```

- [ ] **Step 2:** `uv run pytest tests/ingestion/test_content_guard.py -v` → fails (fixture files missing).
- [ ] **Step 3:** Write the script; run `uv run python tests/fixtures/make_content_guard_fixtures.py`; run it a second time and check `git status` shows the PDFs unchanged (byte-stable).
- [ ] **Step 4:** Tests pass. If a policy fixture is rejected or a record fixture passes, do not bend the rules or the fixture to fit: report it, since that is the spec's false-reject/false-pass case.
- [ ] **Step 5:** `make lint` passes (`check-added-large-files` included). Stage, `clean-code-reviewer`, fix, commit `2.4: add payroll, payslip and salary-band fixtures`.

### Task 4 (conditional): Wire the guard into `ingest_document`

Rebase on `main` first: `git fetch origin && git rebase origin/main`.

**If `src/hrcheck/worker/tasks.py` (2.7) is on `main`:** this PR merges second, so it adds the call (spec "Where it runs"). **Otherwise skip this task**: 2.7's PR wires it.

**Files:**
- Modify: `src/hrcheck/worker/tasks.py` (`ingest_document`)
- Test: `tests/worker/test_tasks.py` (or wherever 2.7 put the task tests)

- [ ] **Step 1: Write the failing test** `test_forbidden_content_fails_without_retry_and_is_never_stored`, using the fakes 2.7's tests use at the task module's boundary: the guard raises `ForbiddenContentError`; assert the job fails with it, no retry is scheduled, and the embedding and `save_document` fakes were never called. If 2.7 already has a no-retry test for `ForbiddenContentError` (raised by a stand-in), extend it instead of adding a duplicate; extend 2.7's step-order test so the guard sits between parsing and splitting.
- [ ] **Step 2:** Run it → fails (guard not called).
- [ ] **Step 3:** Call `reject_forbidden_content(document)` between `parse_document` and `split_into_sections`. No new retry handling: 2.7 already treats `ValueError` as fail-at-once.
- [ ] **Step 4:** `uv run pytest tests/worker -v` → pass; `make lint` passes.
- [ ] **Step 5:** Stage, `clean-code-reviewer`, fix, commit `2.4: run the content guard in ingest_document`.
