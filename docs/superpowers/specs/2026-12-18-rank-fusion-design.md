# 3.3 Reciprocal Rank Fusion

Task 3.3 in [PROGRESS.md](../../../PROGRESS.md). Depends on 3.1 and 3.2 (`ChunkMatch`, both searches).

## Goal

Merge the vector list (3.1) and the keyword list (3.2) into one list, best first, so the reranker
(3.4) gets one set of candidates. The two searches score on different scales (cosine distance vs
`ts_rank`), so fusion uses only each chunk's **position** in each list, not its score.

## What gets built

A new `retriever` package (`src/hrcheck/retriever/__init__.py`, empty) with
`src/hrcheck/retriever/rank_fusion.py`:

- `fuse_by_reciprocal_rank(*ranked_lists: Sequence[ChunkMatch]) -> list[ChunkMatch]`, a pure
  function: no I/O, no session, no settings.
- Each chunk scores `1 / (60 + rank)` in every list it appears in, with `rank` starting at 1, and
  the scores are summed. A chunk found by both searches beats one found by only one of them at the
  same rank.
- `60` is the constant from the original RRF paper (Cormack et al., 2009) and the usual default. It
  is a named module constant, not a setting: nobody tunes it in a demo.
- Chunks are told apart by `chunk_id`; each appears once in the result.
- Sorted by fused score, highest first; equal scores by `chunk_id` ascending, so the order is
  stable (same tie rule as 3.2).
- No `limit`: the result holds every distinct input chunk. 3.5 slices the top 20 for the reranker.
- No lists, or only empty lists, gives `[]`.

`retriever` sits above `storage` in the import-linter layers, so importing `ChunkMatch` is allowed.

## Tests

`tests/retriever/test_rank_fusion.py`, plain unit tests with hand-built `ChunkMatch`es:

- A chunk in both lists ranks above chunks in only one.
- One list alone keeps its order.
- A chunk in both lists appears once.
- Equal scores (rank 1 in list A vs rank 1 in list B) are ordered by `chunk_id`.
- No lists, and empty lists, give `[]`.
- The constant is pinned: with lists `[A, X, B]` and `[Y, Z, B]`, B (2/63 ≈ 0.032) ranks above A
  (1/61 ≈ 0.016). With a constant of 0, A (1) would beat B (2/3), so a dropped constant fails.

## Out of scope

Weights per list, a configurable constant, a `limit`, reranking (3.4) and the retriever (3.5).
A chunk listed twice in one input list: the SQL searches never do that, so it is not handled.

## Builder's calls

- The function and constant names.
- Whether the scores are kept in a `dict` or a `Counter`.
