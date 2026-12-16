# 2.5 Embedding client

Task 2.5 in [PROGRESS.md](../../../PROGRESS.md). Fifth slice of build step 2, Ingestion ([STACK.md §8](../../../STACK.md#8-build-order)).

## Why

Every chunk is stored with its bge-m3 vector (`Chunk.embedding`, 1024 numbers), and every question is embedded the same way before vector search (3.1). Both go through the `embed` TEI service (1.3). This task is the one place that talks to it: it splits texts into requests the server accepts, retries the failures that pass, and turns the rest into one clear error.

## Goal

`EmbeddingClient.embed(texts)` returns one 1024-number vector per text, in input order, or raises `EmbeddingError` saying what went wrong.

## What gets built

- `src/hrcheck/embedding.py`:
  - `EmbeddingClient`, built with `EmbeddingClient.from_settings(settings)`; a context manager that closes its HTTP connection pool.
  - `EmbeddingClient.embed(texts: Sequence[str]) -> list[list[float]]`.
  - `EmbeddingError(RuntimeError)`.
- `Settings`: `EMBED_BATCH_SIZE`, `EMBED_TIMEOUT_SECONDS`, `EMBED_MAX_ATTEMPTS` (below); `.env.example` lists them.
- `pyproject.toml`: `httpx` as a direct dependency (already installed through Docling, so no new package).
- `tests/test_embedding.py`, `tests/test_settings.py`.

### Settings

| Env variable | Type | Default | Why |
| --- | --- | --- | --- |
| `EMBED_BATCH_SIZE` | int, 1–32 | 8 | Texts per request. Capped at TEI's `MAX_CLIENT_BATCH_SIZE` (default 32, not changed in Compose), which refuses larger requests. |
| `EMBED_TIMEOUT_SECONDS` | float, > 0 | 120 | Per request phase (connect, read, write). With `MAX_BATCH_TOKENS=1024` TEI runs about one ~900-token chunk per forward pass on the CPU, so a request of 8 takes seconds to tens of seconds. |
| `EMBED_MAX_ATTEMPTS` | int, 1–6 | 3 | Tries per request, the first included. Waits double from 1 s, so 6 attempts wait at most 31 s in all. |

## Behaviour

- Texts go out in batches of `EMBED_BATCH_SIZE` as `POST /embed {"inputs": [...]}`; TEI's defaults stay (`normalize: true`, the server truncates past 1024 tokens; 2.3 keeps sections under ~900).
- An empty list returns `[]` without a request. A single `str` raises `TypeError` (it is a sequence of characters, and would embed each one).
- A blocked batch waits at most `EMBED_MAX_ATTEMPTS` timeouts plus the waits between them: about 6 minutes with the defaults.
- **Retried** (wait 1 s, 2 s, 4 s ...): timeouts, network errors and a dropped connection (`httpx.TimeoutException`, `NetworkError`, `RemoteProtocolError`), and HTTP 429 (TEI "Overloaded"), 500, 502, 503 (TEI "Unhealthy"), 504.
- **Not retried**, raised at once as `EmbeddingError`: any other httpx error (a bad URL scheme, a proxy error: they fail every time) and any other error status (TEI: 400 empty input, 413/422 validation or tokenizer, 424 model failure). The same input would fail again.
- **Response check**: the body must be a list of exactly one 1024-number vector per text sent; anything else raises `EmbeddingError` (a wrong model behind `EMBED_URL` would otherwise be stored).
- After the last attempt fails, `EmbeddingError` names the attempt count and the last failure; the httpx error is chained as its `__cause__`.

## Logs and errors

- One `embed request failed, retrying` warning per retry: attempt, max attempts, failure (status code or httpx error class), wait, batch size.
- One `texts embedded` info line per `embed` call: text count and request count.
- No text, no vectors, no TEI error message (it can quote the input) in logs or error messages. Pydantic validation errors hide the input.

## How it is checked

Unit tests with `httpx.MockTransport` (no network) and a recording `sleep` (no real waits):

- Vectors come back in input order across several batches; batch sizes follow the setting.
- Empty input makes no request.
- Each retried failure (transport error, timeout, 429, 503) is retried and then succeeds; waits double.
- Retries stop after `max_attempts` with `EmbeddingError`.
- 422 and 424 fail at once, without retry.
- Wrong vector count, wrong dimension and a non-JSON body raise `EmbeddingError`.
- Log lines carry no text; the retry line carries attempt and failure.
- `from_settings` sends to `EMBED_URL` with the configured batch size.
- Settings defaults and bounds.

## Non-goals

- Calling it from ingestion (2.6, 2.7) or search (3.1).
- The `rerank` client (3.4).
- Token counting on the client: 2.3 sizes sections.
- `Retry-After` headers: TEI does not send them.

## Decisions (not made by the owner)

- **Module at `hrcheck.embedding`, outside the import-linter layers**, like `settings`: ingestion (chunks) and retriever (questions) both embed, and those layers may not import each other.
- **Synchronous**, on `httpx.Client`: the Celery worker (2.7) is synchronous; the API (4.7) can run it in a thread. An async twin can come when a caller needs it.
- **httpx**, not requests: already installed (Docling depends on it), timeouts on every phase, and `MockTransport` for tests without a mocking library. Declared as a direct dependency since hrcheck imports it.
- **A small retry loop of our own**, not tenacity or httpx-retries: about ten lines, against a new dependency.
- **Retry policy fixed in code** (1 s first wait, doubling; which statuses retry); only the attempt count is a setting. 424 is not retried: TEI uses it for a model failure on the input, which repeats.
- **Batch size 8** by default, below TEI's limit of 32: a retry repeats at most 8 texts, and each request stays far inside the timeout on a CPU. Not measured yet; tune with `EMBED_BATCH_SIZE`.
- **Vectors as `list[list[float]]`**, the form pgvector's SQLAlchemy column takes; no wrapper type.
