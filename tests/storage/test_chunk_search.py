from typing import TYPE_CHECKING

import pytest

from hrcheck.document_metadata import DocumentMetadata
from hrcheck.ingestion.splitting import Section
from hrcheck.storage.chunk_repository import save_document
from hrcheck.storage.chunk_search import ChunkMatch, search_by_keywords, search_by_vector
from hrcheck.storage.models import EMBEDDING_DIMENSIONS

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

ANNUAL_LEAVE = Section(("Leave", "Annual leave"), 3, 4, "Employees get 22 days.")
SICK_LEAVE = Section(("Leave", "Sick leave"), None, None, "Sick leave needs a note.")
REMOTE_WORK = Section(("Remote work",), 8, 8, "Remote work needs approval.")
# Same length, each word once, so ts_rank orders them only by how many question words they share.
VACATION_CARRYOVER = Section(
    ("Leave", "Carryover"), 5, 5, "Vacation carryover needs manager approval."
)
VACATION_REQUESTS = Section(("Leave", "Requests"), 6, 6, "Vacation requests go to HR.")
EXPENSE_CLAIMS = Section(("Expenses",), 9, 9, "Expense claims need receipts.")


def one_hot(axis: int) -> list[float]:
    vector = [0.0] * EMBEDDING_DIMENSIONS
    vector[axis] = 1.0
    return vector


def leaning_towards(axis: int, weight: float) -> list[float]:
    """Mostly `axis`, partly axis 0, so cosine distance to `one_hot(axis)` grows as weight drops."""
    vector = one_hot(0)
    vector[axis] = weight
    return vector


def save(
    session: Session, policy_name: str, sections: list[Section], vectors: list[list[float]]
) -> None:
    save_document(session, DocumentMetadata(policy_name=policy_name), sections, vectors)


def test_returns_nearest_first_up_to_limit(session: Session) -> None:
    save(
        session,
        "Leave policy",
        [ANNUAL_LEAVE, SICK_LEAVE],
        [leaning_towards(1, 0.5), leaning_towards(1, 3.0)],
    )
    save(session, "Remote policy", [REMOTE_WORK], [one_hot(0)])

    matches = search_by_vector(session, one_hot(1), limit=2)

    assert [match.text for match in matches] == [SICK_LEAVE.text, ANNUAL_LEAVE.text]


def test_match_carries_citation_fields(session: Session) -> None:
    save(session, "Leave policy", [ANNUAL_LEAVE, SICK_LEAVE], [one_hot(1), one_hot(2)])

    with_pages, without_pages = search_by_vector(session, leaning_towards(1, 2.0), limit=2)

    assert with_pages == ChunkMatch(
        chunk_id=with_pages.chunk_id,
        policy_name="Leave policy",
        section_path=("Leave", "Annual leave"),
        page_start=3,
        page_end=4,
        text=ANNUAL_LEAVE.text,
    )
    assert (without_pages.page_start, without_pages.page_end) == (None, None)
    assert without_pages.section_path == ("Leave", "Sick leave")
    assert with_pages.chunk_id != without_pages.chunk_id


def test_empty_index_returns_nothing(session: Session) -> None:
    assert search_by_vector(session, one_hot(1), limit=5) == []


def test_search_leaves_transaction_for_the_caller_to_end(session: Session) -> None:
    search_by_vector(session, one_hot(1), limit=5)

    assert session.in_transaction()


@pytest.mark.parametrize("limit", [0, -1])
def test_limit_below_one_is_rejected(session: Session, limit: int) -> None:
    with pytest.raises(ValueError, match=f"at least 1, got {limit}"):
        search_by_vector(session, one_hot(1), limit=limit)


def save_texts(session: Session, sections: list[Section]) -> None:
    save(session, "Handbook", sections, [one_hot(0)] * len(sections))


def matched_texts(session: Session, question: str, *, limit: int = 5) -> list[str]:
    return [match.text for match in search_by_keywords(session, question, limit=limit)]


def test_keywords_match_any_word(session: Session) -> None:
    save_texts(session, [VACATION_REQUESTS])

    assert matched_texts(session, "How many vacation days do interns get?") == [
        VACATION_REQUESTS.text
    ]


def test_keywords_rank_more_shared_words_first_up_to_limit(session: Session) -> None:
    save_texts(session, [VACATION_REQUESTS, EXPENSE_CLAIMS, VACATION_CARRYOVER])

    assert matched_texts(session, "vacation carryover approval", limit=2) == [
        VACATION_CARRYOVER.text,
        VACATION_REQUESTS.text,
    ]


def test_keywords_match_word_stems(session: Session) -> None:
    save_texts(session, [VACATION_REQUESTS])

    assert matched_texts(session, "vacations") == [VACATION_REQUESTS.text]


def test_keywords_skip_chunks_without_shared_words(session: Session) -> None:
    save_texts(session, [VACATION_REQUESTS, EXPENSE_CLAIMS])

    assert matched_texts(session, "vacation") == [VACATION_REQUESTS.text]


@pytest.mark.parametrize("question", ["what is it?", "", "   "])
def test_keywords_stop_words_only_returns_nothing(session: Session, question: str) -> None:
    save_texts(session, [VACATION_REQUESTS])

    assert matched_texts(session, question) == []


def test_keyword_match_carries_citation_fields(session: Session) -> None:
    save(session, "Leave policy", [ANNUAL_LEAVE, SICK_LEAVE], [one_hot(1), one_hot(2)])

    (match,) = search_by_keywords(session, "sick note", limit=5)

    assert match == ChunkMatch(
        chunk_id=match.chunk_id,
        policy_name="Leave policy",
        section_path=("Leave", "Sick leave"),
        page_start=None,
        page_end=None,
        text=SICK_LEAVE.text,
    )


@pytest.mark.parametrize("limit", [0, -1])
def test_keywords_reject_limit_below_one(session: Session, limit: int) -> None:
    with pytest.raises(ValueError, match=f"at least 1, got {limit}"):
        search_by_keywords(session, "vacation", limit=limit)


def test_keywords_keep_ampersands_inside_words(session: Session) -> None:
    old_forms = Section(("Forms",), 1, 1, "Old forms are at http://x.com/old online.")
    current_forms = Section(("Forms",), 2, 2, "Forms are at http://x.com/a?b=1&c=2 online.")
    save_texts(session, [old_forms, current_forms])

    assert matched_texts(session, "http://x.com/a?b=1&c=2")[0] == current_forms.text
