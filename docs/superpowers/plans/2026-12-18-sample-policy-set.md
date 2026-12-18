# 4.3 Sample Policy Set Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Five realistic HR policy PDFs for a fictional UAE employer, committed under `policies/`, loaded into the running stack with `make ingest-samples`, and proven by CI parsing tests and a live e2e test.

**Architecture:** Policy text lives in Markdown (`policies/source/*.md`). A small generator (`policies/make_policies.py`) renders each source to a committed PDF and its metadata JSON with reportlab. Loading reuses the existing `make ingest`. `src/` is not touched.

**Tech Stack:** Python 3.14, reportlab, Docling (via `hrcheck.ingestion`), pytest, GNU make, Docker Compose.

> **Changed during the build (owner's call):** no Markdown sources or generator are kept. `policies/` holds only the PDFs and their `.json`, as an HR team would provide them. Task 1 and the source/byte-match parts of Task 2 were built, used once to write the PDFs, then removed.

**Spec:** `docs/superpowers/specs/2026-12-18-sample-policy-set-design.md`

## Global Constraints

- No new dependencies. Use reportlab and Docling only (STACK.md is locked).
- Ruff with all rules and ty (warnings are errors) cover `policies/make_policies.py`. Fix the code and add no ignores (CLAUDE.md).
- No personnel data: no salaries or salary bands, no named or numbered employees, no filled-in forms. General pay rules (gratuity formula, overtime premium) are fine.
- Company: **Larkspur Logistics LLC**, fictional, Dubai head office, Abu Dhabi warehouse, about 300 staff, UAE mainland under Federal Decree-Law No. 33 of 2021. Amounts in AED. Effective date 1 January 2026. Owner: People team.
- No disclaimer text inside the PDFs. It lives in `policies/README.md` only.
- No pets anywhere in the policies: the refusal test asks about bringing a dog to the office.
- **Commits (CLAUDE.md overrides the skill's per-task commits):** do not commit until the whole feature works and `make lint` passes. Then make one commit and one push for the whole branch (`4.3-sample-policy-set`, already created), spec and plan included.
- `src/` is untouched, so the branch skips the clean-code review step.

## Review Focus

- **A source file uses Markdown the reader doesn't know** (a `####` heading, a numbered list, `**bold**`, a blank-cell table). Expected: the generator stops and names the file and line, and writes no partial PDF. Pinned in Task 1 (`test_unsupported_line_names_its_line_number`, `test_bold_is_rejected`).
- **A source is edited but its PDF isn't regenerated.** Expected: CI fails. Pinned in Task 2 (`test_committed_files_match_their_sources`).
- **A PDF splits into one giant section** because a heading lost its number or the splitter dropped it. Expected: CI fails. Pinned in Task 2 (`test_policy_has_its_pinned_section`, `test_every_section_has_pages`).
- **`make ingest-samples` while the stack is down.** Expected: it exits non-zero on the first file with `make ingest`'s "could not reach the job queue", and queues nothing after that. Checked by hand in Task 4, step 3.
- **Samples crowd the handbook out of the 4.2 e2e answer.** Expected: the 4.2 test still cites the handbook's own `3.1 Annual leave`, never Larkspur's. Pinned in Task 3 (tightened assertion).

---

### Task 1: Markdown-to-PDF generator

**Files:**
- Create: `policies/__init__.py` (empty, so ruff's INP001 holds without an ignore)
- Create: `policies/make_policies.py`
- Create: `tests/policies/test_make_policies.py`
- Modify: `pyproject.toml` `[tool.pytest]`: `pythonpath = ["tests", "."]`, so tests can `import policies.make_policies`

**Interfaces:**
- Produces (in `policies/make_policies.py`):
  - `POLICIES_DIR: Path` (the `policies/` folder) and `SOURCE_DIR = POLICIES_DIR / "source"`
  - frozen dataclasses `Heading(level: int, text: str)` (level 1 = `#` title, 2 = `##` chapter, 3 = `###` subsection), `Paragraph(text: str)`, `BulletList(items: tuple[str, ...])` and `Table(rows: tuple[tuple[str, ...], ...])`, where the first row is the header; `type Block = Heading | Paragraph | BulletList | Table`
  - `class UnsupportedMarkdownError(ValueError)`
  - `read_blocks(markdown: str) -> list[Block]`
  - `policy_name(blocks: list[Block]) -> str` returns the text of the first block, which must be a level-1 `Heading`, or raises `UnsupportedMarkdownError`
  - `write_policy(source: Path, output_dir: Path) -> None` writes `<stem>.pdf` and `<stem>.json` (`{"policy_name": ...}` as UTF-8 JSON ending in a newline) into `output_dir`
  - `main() -> None` calls `write_policy` for every `SOURCE_DIR/*.md` into `POLICIES_DIR`, in sorted order

- [ ] **Step 1: Write the failing tests** in `tests/policies/test_make_policies.py`:

```python
SAMPLE = """# Leave Policy

## 1 Purpose and scope

### 1.1 Who this covers

All employees of Larkspur Logistics LLC.
Second line of the same paragraph.

- First item
- Second item

| Service | Days |
|---|---|
| 1 year | 30 |
"""

def test_reads_every_supported_block() -> None:
    assert read_blocks(SAMPLE) == [
        Heading(1, "Leave Policy"),
        Heading(2, "1 Purpose and scope"),
        Heading(3, "1.1 Who this covers"),
        Paragraph("All employees of Larkspur Logistics LLC. Second line of the same paragraph."),
        BulletList(("First item", "Second item")),
        Table((("Service", "Days"), ("1 year", "30"))),
    ]

def test_unsupported_line_names_its_line_number() -> None:
    with pytest.raises(UnsupportedMarkdownError, match="line 3"):
        read_blocks("# Title\n\n#### Too deep\n")

def test_bold_is_rejected() -> None:
    with pytest.raises(UnsupportedMarkdownError, match="line 1"):
        read_blocks("Some **bold** text\n")

def test_policy_name_is_the_title() -> None:
    assert policy_name(read_blocks(SAMPLE)) == "Leave Policy"

def test_policy_name_requires_a_title_first() -> None:
    with pytest.raises(UnsupportedMarkdownError):
        policy_name(read_blocks("## 1 Purpose\n"))

def test_write_policy_writes_pdf_and_metadata(tmp_path: Path) -> None:
    source = tmp_path / "leave-policy.md"
    source.write_text(SAMPLE)
    write_policy(source, tmp_path)
    assert (tmp_path / "leave-policy.pdf").read_bytes().startswith(b"%PDF")
    assert json.loads((tmp_path / "leave-policy.json").read_text()) == {"policy_name": "Leave Policy"}

def test_write_policy_is_deterministic(tmp_path: Path) -> None:
    # writes SAMPLE twice into two folders; the PDF bytes are equal
```

Also reject: a table row whose cell count differs from the header (`match="line"`), an empty table cell, and a numbered list line (`1. item`). Add one test each.

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/policies/test_make_policies.py -v`
Expected: collection error, `ModuleNotFoundError: No module named 'policies.make_policies'`

- [ ] **Step 3: Implement `policies/make_policies.py`**

- `read_blocks` goes line by line. Blank lines end the current paragraph or list. A run of non-blank, non-marker lines joins into one `Paragraph` with single spaces. `- ` lines make a `BulletList`. `|`-lines make a `Table`, skipping the `|---|` separator row. `#`, `##` and `###` make headings. Anything else that starts with a marker (`####`, `1.`, `*`, `>`, a code fence) or contains `**`, `__` or `` ` `` raises `UnsupportedMarkdownError(f"line {n}: ...")`, counting lines from 1.
- The PDF layout follows `tests/fixtures/make_handbook.py`: `getSampleStyleSheet()`, the level-1 heading in `Title`, level 2 in `Heading1`, level 3 in `Heading2`, paragraphs in `BodyText`, and bullet lists as `ListFlowable` of `BodyText` paragraphs. Tables use a grid `TableStyle` with a bold header row, `hAlign="LEFT"`, `spaceBefore=6`. Add a `PageBreak` before every level-2 heading except the first. Use `SimpleDocTemplate(..., title=policy_name, invariant=True)`.
- XML-escape text (`xml.sax.saxutils.escape`) before handing it to `Paragraph`, so `&` and `<` in policy text (for example "Travel & expenses") don't break reportlab.
- `write_policy` parses before writing anything, so a bad source leaves no partial PDF.
- Module docstring: what it does, plus "After editing a source, run `uv run python -m policies.make_policies` and commit the sources and outputs together."

- [ ] **Step 4: Run the tests and see them pass**

Run: `uv run pytest tests/policies/test_make_policies.py -v`
Expected: all PASS

- [ ] **Step 5: Lint the new module**

Run: `uv run ruff check policies tests/policies && uv run ruff format --check policies tests/policies && uv run ty check`
Expected: no findings

### Task 2: The five policies

**Files:**
- Create: `policies/source/leave-policy.md`, `working-hours-and-remote-work-policy.md`, `travel-and-expenses-policy.md`, `code-of-conduct-and-disciplinary-policy.md`, `probation-performance-and-end-of-service-policy.md`
- Create (generated): `policies/<same stems>.pdf` and `.json`
- Create: `policies/README.md`
- Create: `tests/policies/test_sample_policies.py`

**Interfaces:**
- Consumes: `write_policy`, `SOURCE_DIR` and `POLICIES_DIR` from Task 1; `parse_document(path) -> DoclingDocument` (`hrcheck.ingestion.parsing`), `split_into_sections(document) -> list[Section]` (`hrcheck.ingestion.splitting`; `Section.section_path: tuple[str, ...]`, `page_start`/`page_end: int | None`), `DocumentMetadata` (`hrcheck.document_metadata`)
- Produces, for Task 3: the five policy names and the pinned sections below

| Stem | Policy name (the `#` title) | Pinned section (last path element) | Its e2e question |
|---|---|---|---|
| `leave-policy` | Leave Policy | `4.1 Sick leave entitlement` | How many days of sick leave on full pay do I get in a year? |
| `working-hours-and-remote-work-policy` | Working Hours and Remote Work Policy | `3.1 Ramadan working hours` | How much shorter is the working day during Ramadan? |
| `travel-and-expenses-policy` | Travel and Expenses Policy | `5.1 Mileage` | What is the mileage rate when I use my own car for business travel? |
| `code-of-conduct-and-disciplinary-policy` | Code of Conduct and Disciplinary Policy | `4.1 Gifts and hospitality` | What is the maximum value of a gift I may accept from a supplier? |
| `probation-performance-and-end-of-service-policy` | Probation, Performance and End of Service Policy | `6.1 Gratuity calculation` | How is my end-of-service gratuity calculated? |

Each answer must be stated in its pinned section and nowhere else in the set. Other sections may refer to the topic but not restate the figure.

- [ ] **Step 1: Write the failing tests** in `tests/policies/test_sample_policies.py`:

```python
PINNED_SECTIONS = {  # stem -> last section path element, from the table above
    "leave-policy": "4.1 Sick leave entitlement", ...
}

@pytest.fixture(scope="module", params=sorted(PINNED_SECTIONS))
def policy_sections(request) -> tuple[str, list[Section]]:
    # parse once per policy: Docling loads models
    return request.param, split_into_sections(parse_document(POLICIES_DIR / f"{request.param}.pdf"))

def test_policy_has_its_pinned_section(policy_sections) -> None:
    stem, sections = policy_sections
    assert PINNED_SECTIONS[stem] in {section.section_path[-1] for section in sections}

def test_every_section_has_pages(policy_sections) -> None:
    _, sections = policy_sections
    assert all(s.page_start is not None and s.page_end is not None for s in sections)

def test_every_pdf_is_a_known_policy() -> None:
    assert {pdf.stem for pdf in POLICIES_DIR.glob("*.pdf")} == set(PINNED_SECTIONS)

def test_metadata_is_valid() -> None:
    for stem in PINNED_SECTIONS:
        DocumentMetadata.model_validate_json((POLICIES_DIR / f"{stem}.json").read_bytes())

def test_committed_files_match_their_sources(tmp_path: Path) -> None:
    for source in sorted(SOURCE_DIR.glob("*.md")):
        write_policy(source, tmp_path)
        for suffix in (".pdf", ".json"):
            name = source.stem + suffix
            assert (tmp_path / name).read_bytes() == (POLICIES_DIR / name).read_bytes(), name

def test_pdfs_have_three_to_six_pages() -> None:
    # parse_document(...).num_pages() for each, 3 <= pages <= 6
```

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/policies/test_sample_policies.py -v`
Expected: FAIL (no PDFs yet)

- [ ] **Step 3: Write the five sources**

Every policy starts with `# <Policy name>`, then `## 1 Purpose and scope` with `### 1.1 Who this policy covers` (all employees of Larkspur Logistics LLC in the UAE, Dubai and Abu Dhabi), `### 1.2 Effective date and ownership` (1 January 2026, People team) and `### 1.3 Relationship to UAE law` (follows Federal Decree-Law No. 33 of 2021; where the law gives more, the law applies). Use 4 to 6 `##` chapters per policy, because each chapter is one page and the target is 3 to 6 pages. Write plain policy prose, 2 to 5 short paragraphs or lists per subsection. Check every legal figure against the law's text as you write. Where Larkspur gives more than the law, say so.

- **Leave Policy:** `2 Annual leave` (2.1 entitlement: 2 days a month after 6 months in the first year, 30 calendar days a year after one year; table by length of service, including Larkspur's extra days after 5 years; 2.2 carry-over: up to 10 days into the next year, used by 31 March; 2.3 leave during probation), `3 Public holidays` (as announced by the UAE government each year; work on a holiday gives a day off in lieu or the overtime premium in the working hours policy), `4 Sick leave` (**4.1 Sick leave entitlement**: 90 days a year after probation: first 15 on full pay, next 30 on half pay, the last 45 unpaid; 4.2 notifying your manager and the medical certificate), `5 Family leave` (maternity 60 days: 45 full pay, 15 half pay; parental leave 5 working days within 6 months of the birth; bereavement 5 days for a spouse, 3 days for a parent, child, sibling or grandparent), `6 Other leave and requests` (Hajj leave once during employment, up to 30 days unpaid; study leave 10 working days a year after 2 years' service for UAE-accredited study; unpaid leave by agreement; 6.4 how to request leave through the HR system, with 2 weeks' notice for annual leave).
- **Working Hours and Remote Work Policy:** `2 Working hours` (law maximum of 8 hours a day and 48 a week; Larkspur's 40-hour week, Monday to Friday, 08:30 to 17:30 with a one-hour break; warehouse shifts by roster; flexible start between 07:30 and 09:30 for office roles), `3 Ramadan` (**3.1 Ramadan working hours**: the working day is 2 hours shorter, for all employees whether or not they fast), `4 Overtime` (approval in advance; 25% premium on the basic hourly wage, 50% between 22:00 and 04:00; work on the weekly rest day gives a day off or 50%; at most 2 hours of overtime a day), `5 Midday break for outdoor work` (no outdoor work between 12:30 and 15:00 from 15 June to 15 September; shaded rest areas and water), `6 Remote and hybrid work` (eligible after probation, office roles only; up to 2 days a week with the manager's agreement; Larkspur provides a laptop and headset; home internet not reimbursed; the security rules for working from home are in the Code of Conduct, section 5).
- **Travel and Expenses Policy:** `2 Before you travel` (line manager approval; trips abroad also need department head approval; book through the travel desk), `3 Flights and hotels` (table: economy for flights under 6 hours, premium economy from 6 hours, business class only for directors on flights over 8 hours; hotel limits per night in AED by city group), `4 Per diem` (table of daily rates in AED by destination group: within the UAE 150, GCC 400, rest of the world 550; covers meals and local transport; no receipts needed), `5 Using your own car` (**5.1 Mileage**: AED 1.00 per km for approved business trips within the UAE, not the commute; Salik tolls and parking reimbursed with receipts), `6 Claims and corporate cards` (claim within 30 days with itemised receipts; what is not reimbursed: fines, alcohol, personal entertainment, upgrades; corporate card for business only, statements reconciled monthly).
- **Code of Conduct and Disciplinary Policy:** `2 How we work` (respect, punctuality, dress code: business casual in the office, issued safety gear in the warehouse), `3 Speaking up` (anti-harassment, how to report, whistleblowing line, no retaliation), `4 Integrity` (**4.1 Gifts and hospitality**: accept nothing worth more than AED 250 from a supplier or customer; everything accepted goes on the gifts register; never cash; 4.2 conflicts of interest), `5 Information and devices` (confidentiality; personal data handled under the UAE Personal Data Protection Law; 5.3 working from home securely: locked screen, no public Wi-Fi without the VPN, no printing at home), `6 Disciplinary process` (investigation; the steps: verbal warning, written warning, final written warning, dismissal; examples of gross misconduct that allow dismissal without notice under the law; the right to be heard; appeal within 5 working days).
- **Probation, Performance and End of Service Policy:** `2 Probation` (up to 6 months; employer notice of 14 days during probation; an employee leaving during probation gives the notice the law requires; reviews at 3 months and at the end), `3 Objectives and reviews` (yearly cycle January to December, mid-year check-in, rating scale table with five labels and their meaning, no pay figures), `4 Performance improvement plans` (when used, 60 to 90 days, support offered, outcomes), `5 Resignation and notice` (table of notice periods: 30 days for staff, 60 days for managers, 90 days for directors; garden leave), `6 End-of-service gratuity` (**6.1 Gratuity calculation**: 21 days of basic salary for each of the first 5 years of service, 30 days for each year after that, no gratuity below 1 year of service, total capped at 2 years' pay; 6.2 when it is paid: within 14 days of the last working day), and the final settlement, clearance and exit interview folded into 6.2 and 6.3.

- [ ] **Step 4: Generate**

Run: `uv run python -m policies.make_policies`
Expected: five `.pdf` and five `.json` files in `policies/`

- [ ] **Step 5: Run the tests and see them pass**

Run: `uv run pytest tests/policies -v`
Expected: all PASS. If a pinned section is missing, look at what `split_into_sections` returned for that PDF and fix the source, never the parser.

- [ ] **Step 6: Write `policies/README.md`**

Cover four things. The disclaimer: Larkspur Logistics LLC is fictional, these are sample policies for hrcheck and not legal advice. The file layout. How to regenerate (`uv run python -m policies.make_policies`, then commit the sources and outputs together; CI checks they match). How to load them (`make up`, then `make ingest-samples`).

### Task 3: Loading the set, and the e2e tests

**Files:**
- Modify: `Makefile` (new `ingest-samples` target, added to `.PHONY`)
- Modify: `tests/e2e/stack.py`: `QueuedHandbook` → `QueuedIngest(upload_id: str, task_id: str)` with the same `job_end_line` property; `make_ingest(document: Path, metadata_file: Path) -> QueuedIngest`; new `ingest_samples() -> list[QueuedIngest]`
- Modify: `tests/e2e/conftest.py` (the handbook fixture keeps its run-unique `policy_name` locally and passes `HANDBOOK_PDF`)
- Modify: `tests/e2e/test_ask_end_to_end.py`, `tests/e2e/test_ingest_end_to_end.py` (use the new names)
- Create: `tests/e2e/test_sample_policies_end_to_end.py`

**Interfaces:**
- Consumes: the policy names, questions and stems in Task 2's table; `policies/*.pdf` and `.json`
- Produces: `make ingest-samples`

- [ ] **Step 1: Add the Make target**

```make
ingest-samples:  ## Queue every sample policy in policies/ (stack must be up)
	@for pdf in policies/*.pdf; do \
		$(MAKE) --no-print-directory ingest FILE="$$pdf" METADATA="$${pdf%.pdf}.json" || exit 1; \
	done
```

- [ ] **Step 2: Refactor `stack.py`**

Both `make_ingest` and `ingest_samples` run make through one private `_run_make(*arguments: str) -> list[QueuedIngest]`. It asserts the exit code is 0 (showing stderr) and returns one `QueuedIngest` per `upload_id=… task_id=…` stdout line. `make_ingest` fails the test (`pytest.fail`) unless exactly one came back. `ingest_samples` fails unless it got one per `policies/*.pdf`. Each failure message says which policy to check by hand, as today. `HANDBOOK_PDF` stays in `stack.py`, and `conftest.py` passes it in.

- [ ] **Step 3: Tighten the 4.2 test**

In `test_covered_question_is_answered_with_a_citation`, ask "How many days of annual leave do I get at Example Corp?". Require a sentence whose `policy_name` is the handbook's run-unique name **and** whose `section_path[-1]` is `"3.1 Annual leave"`. The fixture has to expose the policy name for this, so `queued_handbook` yields a small `(policy_name, QueuedIngest)` pair or a dataclass. Update the module docstring: other policies, including the samples, may be loaded, and the asserts need the handbook's own section.

- [ ] **Step 4: Write `test_sample_policies_end_to_end.py`** (`pytestmark = pytest.mark.e2e`)

```python
@pytest.fixture(scope="module")
def ingested_samples() -> None:
    for queued in ingest_samples():
        assert queued.job_end_line is not None, f"job {queued.task_id} did not end in time"
        assert "ingest finished" in queued.job_end_line, queued.job_end_line

@pytest.mark.usefixtures("ingested_samples")
@pytest.mark.parametrize(("question", "policy_name"), QUESTIONS)  # the five rows of Task 2's table
def test_question_is_answered_from_its_policy(question: str, policy_name: str) -> None:
    answer = ask(question).json()  # status 200 asserted first
    assert answer["refusal_message"] is None, answer
    assert policy_name in {s["policy_name"] for s in answer["sentences"]}, answer

@pytest.mark.usefixtures("ingested_samples")
def test_question_no_policy_covers_is_refused() -> None:
    # "Can I bring my dog to the office?" -> sentences == [], refusal_message == NOT_COVERED_MESSAGE
```

Move `ask`, `ASK_URL` and `ASK_TIMEOUT_SECONDS` from `test_ask_end_to_end.py` into `stack.py` so both modules share them. Add no cleanup: the samples stay loaded under their real names, which is the point.

- [ ] **Step 5: Run the unit suite and the linters**

Run: `make lint`
Expected: every hook passes (the e2e tests are deselected here)

### Task 4: Live run, docs, progress and PR

**Files:**
- Modify: `README.md` (command list: `make ingest-samples  # queue the sample policies in policies/ (stack must be up)`, plus one line pointing to `policies/README.md`)
- Modify: `PROGRESS.md`

- [ ] **Step 1: Bring up the stack and run e2e**

Run: `make up && make test-e2e`
Expected: all e2e tests pass, the existing ingest and ask tests included. If a sample question is answered from the wrong policy, fix the source text (Task 2's rule: the figure lives only in the pinned section), regenerate, rerun `make lint` and rerun.

- [ ] **Step 2: Ask by hand for the PR**

Run, for each of the five questions:
`curl -s localhost:8000/ask -H 'content-type: application/json' -d '{"question": "..."}' | jq`
Expected: an answer citing the matching policy. Save the five outputs for the PR body.

- [ ] **Step 3: Check the stack-down failure**

Run: `make down && make ingest-samples; echo "exit=$?"`
Expected: one "could not reach the job queue" line, `exit=2` (make's non-zero exit), and no second file attempted. Then `make up` again if you need the stack.

- [ ] **Step 4: Update PROGRESS.md**

Under `## 4. Grounding with refusals`, add `- [x] 4.3 Sample policy set: five Larkspur Logistics (fictional UAE employer) policy PDFs in policies/, generated from Markdown, loaded with make ingest-samples` (added after the original build order, at the owner's request). Add a log line (newest first, dated 2026-12-18) naming: the five policies, the generator and its CI byte-match check, `make ingest-samples`, the e2e test, the 4.2 test now requiring the handbook's own policy name, and a note for 5.1 that the samples share the database with the eval handbook and compete for the 6 retrieved sections.

- [ ] **Step 5: Final gates**

Run: `make lint && make image`
Expected: both succeed. `make image` is needed because `pyproject.toml` changed.

- [ ] **Step 6: Commit, push and open the PR**

One commit with everything (spec, plan, `policies/`, tests, Makefile, pyproject, README, PROGRESS), message `4.3 Sample policy set`, ending with the Co-Authored-By line. Push `4.3-sample-policy-set` and open the PR titled `4.3 Sample policy set`. Its body covers what landed, the five live answers from step 2, an `**Affected:**` line (Makefile, e2e helpers, the 4.2 e2e assertion; `src/` untouched) and the Claude Code footer.

- [ ] **Step 7: Wait for CI, then stop**

Run: `gh pr checks --watch`
Expected: green. Report the PR link and status. Do not merge (CLAUDE.md). No clean-code review step, because `src/` is unchanged.
