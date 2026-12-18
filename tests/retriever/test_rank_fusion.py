from hrcheck.retriever.rank_fusion import fuse_by_reciprocal_rank
from hrcheck.storage.chunk_search import ChunkMatch


def chunks(*chunk_ids: int) -> list[ChunkMatch]:
    return [
        ChunkMatch(chunk_id, "Leave policy", ("Leave",), 1, 1, f"Chunk {chunk_id}.")
        for chunk_id in chunk_ids
    ]


def ids(matches: list[ChunkMatch]) -> list[int]:
    return [match.chunk_id for match in matches]


def test_chunk_in_both_lists_ranks_first() -> None:
    assert ids(fuse_by_reciprocal_rank(chunks(1, 2), chunks(3, 2))) == [2, 1, 3]


def test_single_list_keeps_its_order() -> None:
    assert ids(fuse_by_reciprocal_rank(chunks(3, 1, 2))) == [3, 1, 2]


def test_chunk_in_both_lists_appears_once() -> None:
    assert ids(fuse_by_reciprocal_rank(chunks(1, 2), chunks(2, 1))) == [1, 2]


def test_equal_scores_ordered_by_chunk_id() -> None:
    assert ids(fuse_by_reciprocal_rank(chunks(5), chunks(4))) == [4, 5]


def test_no_lists_or_empty_lists_give_nothing() -> None:
    assert fuse_by_reciprocal_rank() == []
    assert fuse_by_reciprocal_rank([], []) == []


def test_two_lower_ranks_beat_one_top_rank() -> None:
    # 2/63 beats 1/61 only because of the smoothing constant 60; without it 1/1 would beat 2/3.
    assert ids(fuse_by_reciprocal_rank(chunks(1, 8, 2), chunks(9, 7, 2))) == [2, 1, 9, 7, 8]
