# 2.2 Docling parsing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `parse_document(path)` returns Docling's `DoclingDocument` for a text PDF or DOCX and raises `DocumentParsingError` for anything else.

**Architecture:** One module, `src/hrcheck/ingestion/parsing.py`, in the `ingestion` layer. A cached `DocumentConverter` (PDF and DOCX, OCR off) behind one function.

**Tech Stack:** Python 3.14, Docling, CPU-only torch, structlog, pytest, reportlab and python-docx (fixtures).

**Spec:** `docs/superpowers/specs/2026-12-16-docling-parsing-design.md`

## Global Constraints

- `do_ocr=False`. Only `InputFormat.PDF` and `InputFormat.DOCX` allowed.
- Reject: Docling `ConversionError`, any status other than `SUCCESS`, a document with no text.
- Limits: 500 pages, 50 MB.
- Logs carry no file name and no document text.
- Don't touch `compose.yaml` or storage code.
- Context7 before using any library API not already in this plan.
- Review before commit: `clean-code-reviewer` on the uncommitted change, fix, then commit.
- Never merge the PR (CLAUDE.local.md). Stop once CI passes and report.

## Review Focus

1. A scanned PDF converts "successfully" into an empty tree → `test_file_without_text_is_rejected`.
2. A text file renamed `.pdf` → in `test_unreadable_files_are_rejected`.
3. Page numbers survive on PDF headings → `test_pdf_keeps_page_numbers`.
4. Document text reaching any log line, Docling's included → `test_logs_carry_no_document_text`.

---

### Task 1: Dependencies and fixtures

**Files:**
- Modify: `pyproject.toml`, `uv.lock`, `.github/workflows/ci.yml`
- Create: `tests/fixtures/make_handbook.py`, `tests/fixtures/handbook.pdf`, `tests/fixtures/handbook.docx`

- [ ] **Step 1:** `uv add docling`; add the `pytorch-cpu` index (`explicit = true`), `[tool.uv.sources]` for `torch` and `torchvision`, and `uv add torch torchvision`. Check `uv.lock` has no `nvidia-*` packages.
- [ ] **Step 2:** `uv add --dev reportlab python-docx`.
- [ ] **Step 3:** Write the generator (one `HANDBOOK` tuple of sections shared by both writers); run it; commit the outputs.
- [ ] **Step 4:** CI: cache `~/.cache/huggingface` keyed on `uv.lock`.

### Task 2: `parse_document`

**Files:**
- Create: `src/hrcheck/ingestion/__init__.py`, `src/hrcheck/ingestion/parsing.py`
- Test: `tests/ingestion/test_parsing.py`

**Interfaces:**
- Produces: `hrcheck.ingestion.parsing.parse_document(path: Path) -> DoclingDocument`, `DocumentParsingError(ValueError)`. Used by 2.3 (splitter) and 2.7 (`ingest_document` task).

- [ ] **Step 1: Write the failing tests.** Module-scoped fixtures parse each handbook once.
  - `test_pdf_keeps_page_numbers`: 4 pages; header "3.1 Annual leave" on page 3.
  - `test_docx_keeps_heading_levels`: "3 Leave" level 1, "3.1 Annual leave" level 2.
  - `test_table_is_kept` (both formats): the table's cells include "Years of service" and "28".
  - `test_unreadable_files_are_rejected` (parametrized, `tmp_path`): `.txt`, text named `.pdf`, garbage `.docx`, empty `.pdf`, truncated PDF, missing file.
  - `test_file_without_text_is_rejected`: a blank-page PDF.
  - `test_page_limit_is_enforced`: monkeypatch the limit to 1.
  - `test_logs_carry_no_document_text`: `document parsed` logged with format and page count; no structlog or stdlib record (DEBUG and up) contains handbook text.
- [ ] **Step 2:** `uv run pytest tests/ingestion -v` → fails (`ModuleNotFoundError`).
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Tests pass; `make lint` passes.
- [ ] **Step 5:** Review (`clean-code-reviewer`), fix, commit `2.2: parse PDF and DOCX with Docling`.

### Task 3: PR

- [ ] **Step 1:** Tick 2.2 in `PROGRESS.md`.
- [ ] **Step 2:** `git push -u origin 2.2-docling-parsing`; open PR titled `2.2 Docling parsing`.
- [ ] **Step 3:** Add the log line with the PR number in a follow-up commit.
- [ ] **Step 4:** Wait for CI; report the link and status. Do not merge.
