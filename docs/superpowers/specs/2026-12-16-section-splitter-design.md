# 2.3 Section splitter

Task 2.3 in [PROGRESS.md](../../../PROGRESS.md). Third slice of build step 2, Ingestion ([STACK.md §8](../../../STACK.md#8-build-order)).

## Why

Every citation names a section and a page (STACK.md §1), and every chunk must fit what the TEI services read: inputs are cut at 1024 tokens, so sections stay under ~900 tokens, leaving room for the question when reranking ([STACK.md TEI settings](../../../STACK.md#tei-settings)). This task cuts the Docling tree from 2.2 into those sections.

## Goal

`split_into_sections(document)` returns, in reading order, the sections of a parsed `DoclingDocument`, each with its section path, page range and text, every text within the token limit.

## What gets built

- `src/hrcheck/ingestion/splitting.py`:
  - `Section`: frozen dataclass, `section_path: tuple[str, ...]`, `page_start: int | None`, `page_end: int | None`, `text: str`. The fields match the `Chunk` model (1.5); a section's index in the list is the chunk's `position`.
  - `split_into_sections(document: DoclingDocument) -> list[Section]`.
  - `MAX_SECTION_TOKENS = 800` and `TOKENIZER_MODEL = "BAAI/bge-m3"`, module constants.
- `tests/ingestion/test_splitting.py`, on both handbook fixtures plus small documents built in the test.
- `tests/test_compose.py`: a test that `TOKENIZER_MODEL` is the `embed` service's model.

## How it is checked

- A numbered heading gets its number's depth ("3.1.1" is level 3, "3.2." level 2); a four-digit year is no number.
- PDF: "3.1 Annual leave" has the path `("3 Leave", "3.1 Annual leave")`, page 3 to 3, and its text holds the leave table as Markdown rows.
- DOCX: same path, no pages.
- The document title is in no path.
- A section running over a page break gets the first and last page.
- An oversized section is split into several sections under the limit, each with the same path.
- Every section, on both fixtures, counts at most `MAX_SECTION_TOKENS` with the bge-m3 tokenizer.
- The input document is not changed.
- One `document split` log line with the section count, no text.

## Decisions (not made by the owner)

- **Docling's `HybridChunker` does the splitting** (already installed with `docling`): it walks the tree by heading, splits oversized sections first at paragraph and table-row boundaries and then inside text, and merges small neighbours under the same heading. Writing this by hand would duplicate it.
- **Tokens are counted with bge-m3's own tokenizer** (`HuggingFaceTokenizer`, via `transformers`, already installed): the embedding service's limit is what matters, and the reranker's tokenizer is close enough at this margin. The tokenizer (~17 MB) downloads into `HF_HOME` on first use, like Docling's models; CI's Hugging Face cache covers it. It follows `main`, as the `embed` service does; a test keeps the model name equal to compose's `--model-id`.
- **Limit 800 tokens**, not 900: the count excludes special tokens, and the reranker needs room for the question inside its 1024. Module constant, like 2.2's limits; no operator need for a setting yet.
- **Heading depth comes from heading numbers when present**: Docling marks every PDF heading as level 1 (2.2), so a heading starting with a section number ("3.1 ...") gets the number's depth (2). Unnumbered headings keep Docling's level. Without numbers, a PDF's path is just the nearest heading. Known limit: an unnumbered PDF heading under a numbered one ("Carry-over" under "3.1 Annual leave") stays level 1, so its path is just `("Carry-over",)`. Nesting it under the last numbered heading would misplace an unnumbered chapter ("Appendix") instead, and a DOCX's levels are already right; real handbooks will show which case is common.
- **The document title is left out of the path**: DOCX has a title item, the PDF does not, and the document's name is already stored on `documents`. Paths are the same for both formats. Titles are matched by text, so a section heading worded exactly like the title would also be dropped; accepted, as a handbook does not repeat its title as a section.
- **The text starts with the section path, one heading per line, then the body**: embeddings and full-text search then see the heading words ("Parental leave"), and the token limit covers exactly what is embedded. Tables are written as compact Markdown rows ("| More than 5 | 28 |"), not Docling's default "row, column = value" sentences: those need a detected header row, and the fixture PDF's table came out as "More than 5, 1 = 28". No column padding, since spaces cost tokens.
- **Pages are `None` for DOCX** (no page provenance, 2.2). The `chunks` page columns are `NOT NULL` today; **2.6 must make them nullable** (with a migration) when it stores DOCX sections. Left out here: the splitter does not store anything, and a fake page 1 would be a wrong citation.
- **The input is copied before heading levels are fixed**, so callers keep Docling's tree as parsed.
- **No custom error**: a parsed document always splits; a tokenizer download failure surfaces as Hugging Face's own error, which the worker (2.7) retries.

## Non-goals

- Storing sections, embeddings (2.5, 2.6).
- Making the page columns nullable (2.6).
- Overlap between neighbouring sections.
