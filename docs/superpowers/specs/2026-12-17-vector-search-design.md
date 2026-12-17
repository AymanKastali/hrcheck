# 3.1 Vector search

Task 3.1 in [PROGRESS.md](../../../PROGRESS.md). First slice of build step 3, Hybrid search and reranking ([STACK.md §8](../../../STACK.md#8-build-order)).

## Why

Answers may only come from the policies that apply to the person asking (STACK.md: "chunks are tagged with country and employee group and filtered by the user's profile"). Retrieval is where that rule is enforced. A chunk from another country's policy, from a group the asker is not in, or from a policy version that is not in force must never reach the answer model, because grounding (4.x) only checks that a sentence matches its cited chunk, not whether the chunk applies to the asker.

The 2.6 spec left one question open for retrieval: several versions of a policy can be stored, so which one is in force? The owner decided: **the version whose effective date is the latest one on or before today.** Example: v1 effective 1 January and v2 effective 1 March are both stored. On 15 February search reads v1. From 1 March it reads v2. Nothing needs to change on that day.

This task is the semantic half of hybrid search. 3.2 adds keyword search with the same filters, 3.3 fuses the two ranked lists, 3.4 reranks, and 3.5 wraps everything as the LangChain retriever.

## Goal

`search_by_vector(session, query_embedding, asker, limit=...)` returns, nearest first, up to `limit` chunks that apply to the asker. Each result carries everything needed to cite it.

## What gets built

- `src/hrcheck/storage/chunk_search.py`, next to `chunk_repository.py`, as the 2.6 spec planned. 3.2 adds keyword search to the same module.
  - `Asker`: a frozen dataclass with `country: str` (ISO alpha-2, as stored), `employee_group: EmployeeGroup` and `today: date`.
  - `ChunkMatch`: a frozen dataclass with `chunk_id`, `policy_name`, `version`, `effective_date`, `section_path: tuple[str, ...]`, `page_start: int | None`, `page_end: int | None` and `text`. 3.2 returns the same type, so 3.3 can fuse both lists by `chunk_id`, and 3.4 and 3.5 get the text and citation fields without another query.
  - `search_by_vector(session: Session, query_embedding: Sequence[float], asker: Asker, *, limit: int) -> list[ChunkMatch]`.
- `tests/storage/test_chunk_search.py`.

**Depends on 2.9**, which must merge first. 2.9 adds `country` to the documents' unique key, so the same policy name and version can be stored for two countries. Without it, a second country's upload overwrites the first's (owner's decision: fix the key in its own task).

Storage is the lowest layer, so the query lives there. It only imports `hrcheck.document_metadata`, which sits outside the layers, just as `chunk_repository` does.

## Behaviour

A chunk is returned only when its document passes all three rules:

1. **Country:** `documents.country = asker.country`.
2. **In force:** within the asker's country, the document is the in-force version of its policy: `effective_date <= asker.today`, and no other version of the same `policy_name` in that country has a later `effective_date` that is also `<= asker.today`. Versions effective in the future are ignored until their date.
3. **Employee group:** `documents.employee_groups` contains `asker.employee_group` or `everyone`.

Rule 2 is applied before rule 3 (builder's call, see Decisions). If v2 of a policy covers only full-time staff and v1 covered everyone, a part-time asker gets nothing from that policy once v2 is in force. They do not fall back to v1.

Ordering and limit:

- Nearest first by cosine distance (`<=>`). This is the HNSW index's operator class (`vector_cosine_ops`, 1.5).
- At most `limit` results, fewer only when fewer chunks pass the filters.
- Two in-force versions of one policy with the same `effective_date` is an upload mistake. The owner decided that HR gives group variants different policy names ("Leave policy – part-time"), so a policy has one in-force version per country. The one ingested last wins (`ingested_at`, then the higher `id`), so the result is deterministic. Saves in one test transaction share `now()`, so the test sets `ingested_at` by hand.

**Filtered HNSW returns too few rows.** pgvector's HNSW scan looks at `hnsw.ef_search` candidates (default 40) and applies the filters afterwards. When most of the nearest chunks belong to other countries or groups, the scan can return fewer than `limit` rows even though more matching chunks exist. pgvector 0.8+ (the image has 1.0) fixes this with iterative index scans. The query runs after `SET LOCAL hnsw.iterative_scan = strict_order`. `strict_order` keeps results exactly in distance order, which matters for ranking. `SET LOCAL` lasts only until the caller's transaction ends.

**Transactions:** the function only reads. It uses the caller's session and never commits or rolls back. SQLAlchemy begins a transaction on the first statement if none is open. The `SET LOCAL` needs that transaction and ends with it.

**Input checks:** `limit < 1` raises `ValueError`. A vector that is not 1024 numbers is left to Postgres, which raises `DataError` ("different vector dimensions"), as 2.6 does for writes.

## Logs and errors

- No logging in this task. The query text and the chunk text are policy and question content, and tracing the retrieval step is 9.2's job.
- Database errors propagate unchanged.

## How it is checked

Against the testcontainers pgvector Postgres used by the storage tests (`tests/conftest.py` fixtures). Documents are stored with `save_document` (2.6), using hand-made vectors so that distances are known.

- Results come back nearest first, and `limit` caps them.
- Every `ChunkMatch` field is filled from the stored document and chunk, including `None` pages.
- Chunks from another country are excluded.
- Group filter: a document for the asker's group, a document for `everyone` and a document for another group. Only the first two are returned.
- In force, with v1 effective 1 January and v2 effective 1 March. With `today` on 15 February only v1's chunks come back. On 1 March only v2's. On 31 December of the year before, nothing.
- The in-force choice is per country. With "Leave policy" v1 stored for AE and v1 and v2 stored for SA (same version labels, possible after 2.9), a newer SA version does not hide AE's v1.
- In force before group (the part-time example above) returns nothing for that policy.
- Same effective date: the version ingested last wins.
- Iterative scan: `SET LOCAL enable_seqscan = off` forces the HNSW index. Store many chunks in another country nearer to the query than the asker's 5 chunks, more than `ef_search`. `limit=5` still returns all 5. This test fails without the `SET LOCAL hnsw.iterative_scan`.
- `limit=0` raises `ValueError`.
- A wrong-length query vector raises `DataError`.

## Non-goals

- Embedding the question. The caller (3.5) uses `EmbeddingClient` (2.5). bge-m3 needs no query prefix.
- Keyword search (3.2), fusion (3.3), reranking (3.4), the LangChain retriever and its `Document` metadata format (3.5).
- Picking the candidate count. 3.5 sets `limit`. STACK.md's "top 20 → keep 6" is the reranker's input and output, not this query's.
- Asking for a missing profile (4.6). `Asker` requires every field.
- Askers in more than one group. A profile has one group (STACK.md, 8.1 profile picker).
- Policies that apply across countries. `country` is required on every document (2.1).
- Tuning `ef_search` or index parameters. The corpus is one company's HR policies. Revisit if 3.6 or the 25 s target show a problem.

## Decisions by the owner

- A policy's in-force version is the one with the latest effective date on or before today.
- A policy is identified by `policy_name` and `country`. 2.9 makes the database key match.
- Group variants of a policy get different policy names. They are not same-date versions of one policy.

## Decisions (not made by the owner)

- **Rule 2 before rule 3:** the in-force version is chosen per policy and country, then the group filter applies. A new version that narrows its groups is taken as HR's intent. Filtering groups first would silently answer part-timers from a superseded policy.
- **`today` is passed in** inside `Asker`, not read from the database clock. Tests can fix it, and the API (4.7) chooses the date, by default the server's local date.
- **Ties on `effective_date` go to the latest `ingested_at`**, rather than raising or returning both.
- **The query lives in storage** (`chunk_search.py`), next to the write path, and returns plain dataclasses, not ORM objects or LangChain types. The retriever layer (3.5) maps them.
- **No score in `ChunkMatch`.** RRF (3.3) uses only rank, which is the list order. Add a score when something reads it.
- **`strict_order` iterative scan**, not `relaxed_order`, because exact order matters for RRF.
- **`limit` is required**, with no default, so the candidate count is decided in one place (3.5).
