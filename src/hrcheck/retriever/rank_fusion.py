"""Merges ranked search results into one list by Reciprocal Rank Fusion, using ranks only."""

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
    fused_scores: dict[int, float] = {}
    chunks_by_id: dict[int, ChunkMatch] = {}
    for ranked_list in ranked_lists:
        for rank, chunk in enumerate(ranked_list, start=1):
            rank_score = 1 / (RANK_SMOOTHING + rank)
            fused_scores[chunk.chunk_id] = fused_scores.get(chunk.chunk_id, 0.0) + rank_score
            chunks_by_id.setdefault(chunk.chunk_id, chunk)
    best_first = sorted(fused_scores, key=lambda chunk_id: (-fused_scores[chunk_id], chunk_id))
    return [chunks_by_id[chunk_id] for chunk_id in best_first]
