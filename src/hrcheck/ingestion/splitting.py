"""Cuts a parsed policy document into sections small enough to embed and rerank.

Each section keeps the heading path and pages a citation names. Docling's `HybridChunker` walks
the tree by heading, splits oversized sections at paragraph and table-row boundaries (then inside
text) and merges small neighbours under the same heading.

Tokens are counted with the embedding model's own tokenizer, downloaded from Hugging Face into
`HF_HOME` on first use.
"""

import re
from dataclasses import dataclass
from functools import cache
from typing import TYPE_CHECKING

import structlog
from docling_core.transforms.chunker.doc_chunk import DocChunk
from docling_core.transforms.chunker.hierarchical_chunker import (
    ChunkingDocSerializer,
    ChunkingSerializerProvider,
)
from docling_core.transforms.chunker.hybrid_chunker import HybridChunker
from docling_core.transforms.chunker.tokenizer.huggingface import HuggingFaceTokenizer
from docling_core.transforms.serializer.markdown import MarkdownTableSerializer
from docling_core.types.doc import SectionHeaderItem, TitleItem

if TYPE_CHECKING:
    from docling_core.transforms.serializer.base import BaseDocSerializer
    from docling_core.types.doc import DoclingDocument

TOKENIZER_MODEL = "BAAI/bge-m3"  # the embed service's model in compose.yaml
# TEI cuts inputs at 1024 tokens; the reranker also needs room for the question.
MAX_SECTION_TOKENS = 800
# The number opening a heading ("3.1 Annual leave"); at most three digits a part, so a heading
# that opens with a year ("2026 update") has no number.
SECTION_NUMBER_PATTERN = re.compile(r"(\d{1,3}(?:\.\d{1,3})*)\.?\s")

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class Section:
    """One piece of a document, as a chunk stores it; pages are `None` for DOCX, which has none.

    `text` is the section path, one heading per line, then the body, so search sees the heading
    words; it counts at most `MAX_SECTION_TOKENS` tokens.
    """

    section_path: tuple[str, ...]
    page_start: int | None
    page_end: int | None
    text: str


def split_into_sections(document: DoclingDocument) -> list[Section]:
    """Return the sections of `document` in reading order; `document` itself is not changed.

    The document title is left out of every path: only DOCX marks one, and the policy name is
    stored on the document already.
    """
    numbered_document = _with_heading_depth_from_numbers(document)
    title_texts = _title_texts(numbered_document)
    chunks = _chunker().chunk(numbered_document)
    # `chunk()` is typed as returning the base chunk type; HybridChunker yields `DocChunk`s.
    sections = [_section_from(DocChunk.model_validate(chunk), title_texts) for chunk in chunks]

    # Log the count only: section text is policy content and must not reach logs.
    logger.info("document split", section_count=len(sections))
    return sections


def _with_heading_depth_from_numbers(document: DoclingDocument) -> DoclingDocument:
    # Docling reads every PDF heading as level 1; "3.1" says the heading is level 2.
    numbered_document = document.model_copy(deep=True)
    for item in numbered_document.texts:
        if not isinstance(item, SectionHeaderItem):
            continue
        section_number = SECTION_NUMBER_PATTERN.match(item.text)
        if section_number is None:
            continue
        heading_depth = section_number.group(1).count(".") + 1
        item.level = heading_depth
    return numbered_document


def _title_texts(document: DoclingDocument) -> set[str]:
    return {item.text for item in document.texts if isinstance(item, TitleItem)}


def _section_from(chunk: DocChunk, title_texts: set[str]) -> Section:
    headings = chunk.meta.headings or []
    section_path = tuple(heading for heading in headings if heading not in title_texts)
    text = "\n".join([*section_path, chunk.text])
    page_numbers = _page_numbers(chunk)
    page_start = min(page_numbers, default=None)
    page_end = max(page_numbers, default=None)
    return Section(section_path, page_start=page_start, page_end=page_end, text=text)


def _page_numbers(chunk: DocChunk) -> list[int]:
    # Empty for DOCX: Docling gives its items no page provenance.
    return [provenance.page_no for item in chunk.meta.doc_items for provenance in item.prov]


@cache
def _chunker() -> HybridChunker:
    # Built once per process: loading the tokenizer reads its files from disk or the network.
    tokenizer = HuggingFaceTokenizer.from_pretrained(TOKENIZER_MODEL, max_tokens=MAX_SECTION_TOKENS)
    return HybridChunker(
        tokenizer=tokenizer, serializer_provider=_MarkdownTableSerializerProvider()
    )


class _MarkdownTableSerializerProvider(ChunkingSerializerProvider):
    """Writes tables as compact Markdown ("| More than 5 | 28 |").

    Docling's default "row, column = value" sentences need a detected header row, and PDF tables
    often come without one ("More than 5, 1 = 28"). No column padding: spaces cost tokens.
    """

    def get_serializer(self, doc: DoclingDocument) -> BaseDocSerializer:
        serializer = ChunkingDocSerializer(doc=doc, table_serializer=MarkdownTableSerializer())
        # Copied, not rebuilt, to keep the chunking defaults (no images, no escaping).
        compact_params = serializer.params.model_copy(update={"compact_tables": True})
        return serializer.model_copy(update={"params": compact_params})
