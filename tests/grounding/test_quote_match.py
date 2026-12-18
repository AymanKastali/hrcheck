import pytest

from hrcheck.grounding.answer_schema import DraftAnswer, DraftSentence
from hrcheck.grounding.quote_match import keep_quoted_sentences, normalize_whitespace

SECTIONS = {
    1: "Employees get 25 days of annual leave\nper calendar year.",
    2: "Sick leave requires a doctor's note after three days.",
}


def draft(*sentences: tuple[str, int, str]) -> DraftAnswer:
    return DraftAnswer(
        sections_answer_question=True,
        sentences=[
            DraftSentence(text=text, chunk_id=chunk_id, quote=quote)
            for text, chunk_id, quote in sentences
        ],
    )


def test_exact_quote_is_kept() -> None:
    kept = keep_quoted_sentences(
        draft(("You get 25 days.", 1, "25 days of annual leave")), SECTIONS
    )

    assert [sentence.quote for sentence in kept] == ["25 days of annual leave"]


@pytest.mark.parametrize(
    "quote",
    [
        "annual leave per calendar year",  # the section breaks the line here
        "  25  days\tof annual leave",
    ],
)
def test_quote_differing_only_in_whitespace_is_kept(quote: str) -> None:
    kept = keep_quoted_sentences(draft(("You get 25 days.", 1, quote)), SECTIONS)

    assert len(kept) == 1


@pytest.mark.parametrize(
    "quote",
    [
        "25 days of yearly leave",
        "25 Days of annual leave",
        "30 days of annual leave",
        "",
        "   ",
    ],
)
def test_unmatched_or_empty_quote_is_dropped(quote: str) -> None:
    assert keep_quoted_sentences(draft(("You get 25 days.", 1, quote)), SECTIONS) == []


@pytest.mark.parametrize("text", ["", "   "])
def test_empty_sentence_text_is_dropped(text: str) -> None:
    assert keep_quoted_sentences(draft((text, 1, "25 days of annual leave")), SECTIONS) == []


def test_unknown_chunk_is_dropped_even_if_quote_exists_elsewhere() -> None:
    assert keep_quoted_sentences(draft(("You need a note.", 3, "doctor's note")), SECTIONS) == []
    assert keep_quoted_sentences(draft(("You need a note.", 1, "doctor's note")), SECTIONS) == []


def test_kept_sentences_keep_their_order() -> None:
    answer = draft(
        ("You get 25 days.", 1, "25 days of annual leave"),
        ("Made up.", 2, "five days of sick leave"),
        ("You need a note.", 2, "doctor's note"),
    )

    kept = keep_quoted_sentences(answer, SECTIONS)

    assert [sentence.text for sentence in kept] == ["You get 25 days.", "You need a note."]


def test_normalize_whitespace() -> None:
    assert normalize_whitespace(" a\n\tb  c ") == "a b c"
