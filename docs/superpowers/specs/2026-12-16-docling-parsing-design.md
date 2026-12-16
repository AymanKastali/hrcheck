# 2.2 Docling parsing

Task 2.2 in [PROGRESS.md](../../../PROGRESS.md). Second slice of build step 2, Ingestion ([STACK.md §8](../../../STACK.md#8-build-order)).

## Why

Every citation names a section and a page (STACK.md §1). The section splitter (2.3) needs a document tree that still knows its headings and the page each piece of text sits on. Docling builds that tree (STACK.md: "PDF parsing: Docling, OCR off by default", `worker`, CPU). This task is the one place that turns an uploaded file into that tree, and refuses files it cannot read properly.

## Goal

`parse_document(path)` returns Docling's `DoclingDocument` for a text PDF or DOCX, and raises `DocumentParsingError` with a clear message for anything else.

## What gets built

- Dependency: `docling` (latest, `uv add`). `torch` and `torchvision` are added as direct dependencies only so `[tool.uv.sources]` can pin them to the PyTorch CPU index.
- `src/hrcheck/ingestion/parsing.py`, in the `ingestion` import-linter layer (new package `hrcheck.ingestion`):
  - `parse_document(path: Path) -> DoclingDocument`.
  - `DocumentParsingError(ValueError)`.
  - One `DocumentConverter`, built on first use and reused: PDF and DOCX only, `do_ocr=False`.
- `tests/fixtures/make_handbook.py`, and the committed `handbook.pdf` and `handbook.docx` it writes: a made-up "Example Corp" handbook, four numbered chapters on four PDF pages, two heading levels, an annual-leave table.
- `tests/ingestion/test_parsing.py`.
- CI caches the Hugging Face model cache.

## What is rejected

| Input | Why |
| --- | --- |
| Any format other than PDF or DOCX (detected from content, not the file name) | v1 documents are text PDF or DOCX (STACK.md §1) |
| Corrupt, empty or truncated file | Docling reports a failed conversion |
| More than 500 pages or 50 MB | Bounds worker memory and time; a handbook is far below both |
| Partly converted (`PARTIAL_SUCCESS`) | Missing pages would make the assistant say "not covered" for policies that exist |
| No text at all (scanned PDF) | OCR is off; an empty tree would ingest silently |

## How it is checked

- Text PDF: four pages; "3.1 Annual leave" is a section header on page 3; the table holds the leave rows.
- DOCX: "3 Leave" is a level-1 header, "3.1 Annual leave" level 2; the table holds the leave rows.
- Each rejected input above raises `DocumentParsingError` (page limit tested with a lowered limit).
- Parsing logs one `document parsed` line with format and page count; no line, from hrcheck or Docling, contains document text.
- `make lint` passes, image build included.

## Non-goals

- Splitting into sections, token counts, section paths (2.3).
- Forbidden-content checks (2.4).
- The worker service, its volumes and task time limits (2.7).
- OCR, images, formulas.

## Decisions (not made by the owner)

- **Return Docling's own tree**, no wrapper type: 2.3 walks `DoclingDocument` directly (`iterate_items()`, `SectionHeaderItem.level`, `item.prov[*].page_no`).
- **CPU-only torch** from `https://download.pytorch.org/whl/cpu`: PyPI's Linux wheels pull ~3 GB of CUDA libraries the CPU-only worker never uses. The local environment went from 5.5 GB to 1.6 GB. The app image grows from 345 MB to 2.8 GB (torch alone is 0.8 GB); slimming Docling's extras (its unused OCR engine) is left for later.
- **Models are not baked into the image.** Docling downloads its layout and table models (~0.5 GB) from Hugging Face into `HF_HOME` on first use. The image is shared by five services and only the worker needs them; 2.7 mounts the existing `hf-cache` volume at the worker's `HF_HOME` so they download once. Compose is not touched here (1.6 is in flight).
- **Formats come from Docling's content detection**, not the file extension: a PDF named `.txt` is accepted as a PDF, a text file named `.pdf` is rejected.
- **Limits are module constants** (500 pages, 50 MB), not settings: no operator need yet; promote them to `Settings` when one appears.
- **No per-document timeout**: a timeout would surface as `PARTIAL_SUCCESS` (rejected anyway); the Celery task time limit in 2.7 bounds run time.
- **Logs and errors**: one line with format and page count. No text, and no file name (an upload name can name a person): error messages are our own, with Docling's error chained as the cause. Docling's own INFO lines name the file, so callers (2.7) pass a stored path named by an upload ID, never the uploader's file name.
- **A missing file raises `FileNotFoundError`**, not `DocumentParsingError`: a wrong path is the caller's bug, not a bad upload.
- **Fixture generator** uses `reportlab` (dev only) for the PDF and `python-docx` (dev; Docling already depends on it) for the DOCX. The PDF is byte-for-byte reproducible; the DOCX is reproducible in content only (zip timestamps).

## Known limits, for 2.3

- **PDF heading levels are flat**: Docling marks every PDF heading, the title included, as level 1. Depth must come from heading numbers ("3.1") in PDFs.
- **DOCX has no page numbers**: Docling's Word backend gives no page provenance, since a DOCX has no fixed pages. DOCX citations carry the section only.
