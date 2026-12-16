"""Reads an uploaded policy file, a text PDF or a DOCX, into Docling's document tree.

The tree keeps each heading and, for PDFs, the page every piece of text sits on, which
citations need. Files that cannot be read completely are rejected rather than half-ingested:
a missing page would make the assistant say "not covered" for a policy that exists.

Docling downloads its layout and table models from Hugging Face into `HF_HOME` on first use.
Docling's own log lines name the file, so callers pass a stored path named by an upload ID,
never the uploader's file name.
"""

from functools import cache
from typing import TYPE_CHECKING

import structlog
from docling.datamodel.base_models import ConversionStatus, InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling.exceptions import ConversionError

if TYPE_CHECKING:
    from pathlib import Path

    from docling_core.types.doc import DoclingDocument

# Far above any handbook; they bound the worker's memory and time on a hostile upload.
MAX_PAGES = 500
MAX_FILE_BYTES = 50 * 1024 * 1024

logger = structlog.get_logger(__name__)


class DocumentParsingError(ValueError):
    """The file is not a complete, readable text PDF or DOCX; the message says why."""


def parse_document(path: Path) -> DoclingDocument:
    """Return the document tree of the PDF or DOCX at `path`, or raise `DocumentParsingError`.

    The format is detected from the content, not the file name. Error messages never include
    the path; the Docling error that caused one is chained as its `__cause__`.
    """
    try:
        conversion = _converter().convert(
            path, max_num_pages=MAX_PAGES, max_file_size=MAX_FILE_BYTES
        )
    except ConversionError as error:
        message = f"not a readable PDF or DOCX, or over {MAX_PAGES} pages or {MAX_FILE_BYTES} bytes"
        raise DocumentParsingError(message) from error

    # Docling raises on failure, so any status but SUCCESS here means pages were lost.
    is_partly_converted = conversion.status is not ConversionStatus.SUCCESS
    if is_partly_converted:
        message = f"only part of the document could be read (status: {conversion.status.value})"
        raise DocumentParsingError(message)

    document = conversion.document
    has_text = bool(document.texts)
    if not has_text:
        message = "no text found; scanned documents are not supported (OCR is off)"
        raise DocumentParsingError(message)

    # No file name or text: an upload's name can identify a person.
    logger.info(
        "document parsed",
        file_format=conversion.input.format.value,
        page_count=document.num_pages(),
    )
    return document


@cache
def _converter() -> DocumentConverter:
    # Built once per process: the models load on the first conversion and stay loaded.
    text_pdf_only = PdfPipelineOptions(do_ocr=False)
    return DocumentConverter(
        allowed_formats=[InputFormat.PDF, InputFormat.DOCX],
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=text_pdf_only)},
    )
