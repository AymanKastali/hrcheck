"""Keeps only the drafted sentences whose quote appears word for word in the section they cite.

This, not the prompt, is what guarantees every answer sentence is grounded in a policy: exact
substring after whitespace normalization, case-sensitive, no fuzzy matching.
"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

    from hrcheck.grounding.answer_schema import DraftAnswer, DraftSentence


def normalize_whitespace(text: str) -> str:
    """Every run of whitespace becomes one space, ends trimmed: PDF text breaks lines anywhere."""
    return " ".join(text.split())


def keep_quoted_sentences(draft: DraftAnswer, sections: Mapping[int, str]) -> list[DraftSentence]:
    """Return, in order, the sentences with text whose quote is in the section they cite.

    `sections` maps chunk ID to section text; a sentence citing any other chunk is dropped, even
    if its quote appears in another section.
    """
    normalized_sections = {
        chunk_id: normalize_whitespace(text) for chunk_id, text in sections.items()
    }
    return [
        sentence
        for sentence in draft.sentences
        if _is_quoted_in_cited_section(sentence, normalized_sections)
    ]


def _is_quoted_in_cited_section(
    sentence: DraftSentence, normalized_sections: Mapping[int, str]
) -> bool:
    cited_section = normalized_sections.get(sentence.chunk_id)
    if cited_section is None:
        return False
    quote = normalize_whitespace(sentence.quote)
    has_quote = bool(quote)
    has_text = bool(sentence.text.strip())
    is_quote_in_section = quote in cited_section
    return has_text and has_quote and is_quote_in_section
