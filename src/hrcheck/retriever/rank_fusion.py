"""Merges ranked search results into one list by Reciprocal Rank Fusion, using ranks only."""

from fractions import Fraction
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

    from hrcheck.storage.chunk_search import ChunkMatch

# The usual RRF constant (Cormack et al., 2009): keeps the top ranks from outweighing the rest.
RANK_SMOOTHING = 60


def fuse_by_reciprocal_rank(*ranked_lists: Sequence[ChunkMatch]) -> list[ChunkMatch]:
    """Returns each distinct chunk once, highest fused score first, ties by chunk ID.

    A chunk scores `1 / (RANK_SMOOTHING + rank)` in each list it is in, rank 1 first, summed.
    """
    # Exact fractions, so sums that are equal on paper also compare equal and the tie rule holds.
    fused_scores: dict[ChunkMatch, Fraction] = {}
    for ranked_list in ranked_lists:
        for rank, chunk in enumerate(ranked_list, start=1):
            rank_score = Fraction(1, RANK_SMOOTHING + rank)
            fused_scores[chunk] = fused_scores.get(chunk, Fraction(0)) + rank_score

    def highest_score_then_lowest_id(chunk: ChunkMatch) -> tuple[Fraction, int]:
        return -fused_scores[chunk], chunk.chunk_id

    return sorted(fused_scores, key=highest_score_then_lowest_id)
