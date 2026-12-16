# 2.3 Section splitter Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `split_into_sections(document)` cuts a parsed `DoclingDocument` into sections with path, pages and text, each under 800 bge-m3 tokens.

**Architecture:** One module, `src/hrcheck/ingestion/splitting.py`, in the `ingestion` layer. Docling's `HybridChunker` with a cached bge-m3 `HuggingFaceTokenizer`, on a copy of the tree whose numbered headings get their depth from the number.

**Tech Stack:** Python 3.14, docling-core (`HybridChunker`, `HuggingFaceTokenizer`), transformers, structlog, pytest.

**Spec:** `docs/superpowers/specs/2026-12-16-section-splitter-design.md`

## Global Constraints

- No new dependencies; no `Settings` or model changes.
- Limit: 800 tokens counted with `BAAI/bge-m3`.
- Logs carry no document text.
- Review before commit: `clean-code-reviewer` on the uncommitted change, fix, then commit.
- Never merge the PR (CLAUDE.local.md). Stop once CI passes and report.

## Review Focus

1. PDF headings are flat → `test_pdf_section_path_follows_heading_numbers`.
2. An oversized section → `test_oversized_section_is_split_under_the_limit`.
3. Page ranges over a page break → `test_section_over_a_page_break_spans_both_pages`.

---

### Task 1: `split_into_sections`

**Files:**
- Create: `src/hrcheck/ingestion/splitting.py`
- Test: `tests/ingestion/test_splitting.py`, `tests/test_compose.py`

**Interfaces:**
- Consumes: `parse_document` (2.2).
- Produces: `split_into_sections(document: DoclingDocument) -> list[Section]`, `Section`, `MAX_SECTION_TOKENS`, `TOKENIZER_MODEL`. Used by 2.6 (chunk repository) and 2.7 (`ingest_document`).

- [ ] **Step 1: Write the failing tests** (handbooks parsed once per module; small documents built with `DoclingDocument.add_heading` / `add_text`).
- [ ] **Step 2:** `uv run pytest tests/ingestion/test_splitting.py -v` → fails (`ModuleNotFoundError`).
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Tests pass; `make lint` passes.
- [ ] **Step 5:** Review (`clean-code-reviewer`), fix, commit `2.3: split the Docling tree into sections`.

### Task 2: PR

- [ ] **Step 1:** `git push -u origin 2.3-section-splitter`; open PR titled `2.3 Section splitter`.
- [ ] **Step 2:** Wait for CI; report the link and status. Do not merge. PROGRESS.md is ticked after the merge.
