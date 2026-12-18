# 4.2 Ask API

Task 4.2 in [PROGRESS.md](../../../PROGRESS.md). Depends on 3.4 (`PolicyRetriever`) and 4.1
(`PolicyAnswerer`, `GroundedAnswer`). Implements the `api` row of STACK.md §4.

## Goal

A person (and later the UI, 7.1, and the evals, 5.1) asks one HR question over HTTP and gets back
either cited sentences or the refusal, exactly as 4.1 produced them. First time the whole
pipeline runs against the real model: the e2e test is where 4.1's quote match meets `qwen3.5:9b`.

`POST /ask` → retriever (6 sections) → answerer → JSON. No agent loop yet: 6.1 swaps the body of
the endpoint for the LangGraph agent and keeps the HTTP contract.

## The HTTP contract

### `POST /ask`

Request body: `{"question": "<text>"}`.

- `question`: string, stripped of surrounding whitespace, 1–1000 characters after stripping, no
  control characters other than tab, line feed and carriage return (Postgres rejects NUL in a
  query, which would otherwise be a `500`). Anything else (missing, empty, blank, too long,
  control characters, wrong type, extra fields) is a `422`. 1000 characters is far above any real HR question and keeps the prompt well inside the
  8k context next to 6 sections.

`200` response body: `GroundedAnswer` from 4.1, serialised as is (FastAPI serialises dataclasses
in `response_model`):

```json
{
  "sentences": [
    {"text": "...", "quote": "...", "chunk_id": 12, "policy_name": "Employee handbook",
     "section_path": ["3 Leave", "3.1 Annual leave"], "page_start": 2, "page_end": 2}
  ],
  "refusal_message": null,
  "closing": "For your specific case, contact HR."
}
```

A refusal is a `200` with `"sentences": []` and `"refusal_message": "This is not covered in your HR
policies."`. A refusal is a correct answer, not an error.

`503` when an outside service the answer needs fails: the answer model (`AnswerGenerationError`),
the embed service (`EmbeddingError`, which includes `EmbeddingUnavailableError`) or the database
(SQLAlchemy `OperationalError`, e.g. Postgres down). Body:
`{"detail": "The HR assistant is temporarily unavailable. Try again in a minute."}`. One warning
log line per 503 with the failing part (`answer_model`, `embed`, `database`) and the error class
only. A rerank failure is never a 503: 3.4 already falls back to the fused order.

Any other exception is a bug: a catch-all handler returns `500 {"detail": "Internal error."}` and
logs one error line with the error class and the module and line where it was raised, never the
exception message or a full traceback (either can quote the question, which may be personal).

The `422` body must not echo the question either: FastAPI's default validation error includes the
`input` value. A validation handler returns the errors with `input` (and `ctx`, which can hold
it) removed.

### `GET /health`

`200 {"status": "ok"}` when the process serves requests. Liveness only, no dependency checks:
Compose's `depends_on` already waits for every dependency to be healthy, and checking Ollama on
every probe would wake the model.

## What gets built

### `src/hrcheck/api/`

New package at the top layer (beside `worker`), so it may import `grounding`, `retriever`,
`storage` and the root modules. It never imports `worker`.

- `api/app.py`: the FastAPI app.
  - **Shared clients, built once per process** in the lifespan (FastAPI lifespan dependencies,
    `Depends(..., scope="lifespan")`, or a plain `lifespan=` handler; the builder picks whichever
    the installed FastAPI version supports and documents): the database engine, `EmbeddingClient`,
    `RerankClient`, `PolicyRetriever`, `PolicyAnswerer`. Closed at shutdown (engine disposed, the
    two TEI clients closed).
  - **The question's embed client is not the worker's.** `EmbeddingClient.from_settings` uses the
    ingestion settings (120 s timeout, 3 attempts with backoff: about 6 minutes on an outage).
    The API builds its own with the existing constructor and `http_client_for`: one attempt, batch
    size 1, a 10 s timeout, as module constants in `api/app.py` (`QUESTION_EMBED_TIMEOUT_SECONDS`,
    with a comment: one short text embeds in well under a second on the CPU; a person is
    waiting, like reranking in 3.4). No new setting: it is a product budget, not an operator knob.
  - `POST /ask` is a plain `def` (sync) endpoint: the retriever and answerer are sync, and FastAPI
    runs sync endpoints in its thread pool, so the event loop never blocks. It calls
    `retriever.invoke(question)` then `answerer.answer(question, sections)` and returns the result.
  - Exception handlers turn the three failure families above into the `503`.
  - One info log per answered question: `duration_seconds` and `refused` only. Never the question,
    a section or the answer.
- `api/__main__.py`: `python -m hrcheck.api`. Reads `Settings.settings_cached()` first (a bad
  setting stops the service at start), calls `configure_logging`, then runs uvicorn on
  `0.0.0.0:8000` with uvicorn's own log config turned off (`log_config=None`) so its lines go
  through `configure_logging` like every other service. Uvicorn's access log stays on: it carries
  method, path and status, never bodies.

Tests build the app with fakes or mock transports in place of the shared clients; the builder
chooses the seam (dependency overrides, or a `create_app(...)` taking the built parts), as long as
the production wiring itself is covered by at least one test that goes through the real
`from_settings` builders on mock transports.

### Database engine, one definition

The worker builds its engine in `worker/tasks.py` (`hide_parameters=True`, `pool_pre_ping=True`).
The API needs the same engine, and `api` may not import `worker`. Move the engine construction to
`storage/database.py` as `create_database_engine(settings) -> Engine` (both options and their
comments move with it). The worker's cached `database_engine()` calls it; its tests keep passing
unchanged.

### Compose

New `api` service:

- `image: hrcheck:dev`, `command: [python, -m, hrcheck.api]`.
- Same environment block as `worker` (Postgres credentials, `ANSWER_MODEL`, `LOG_LEVEL`,
  `LOG_FORMAT`).
- `ports: ["127.0.0.1:8000:8000"]`: the only published port, loopback only (STACK.md §4).
- `depends_on`: `migrate` completed successfully; `postgres`, `embed`, `rerank`, `ollama` healthy.
- Health check: a one-line Python `urllib` request to `http://127.0.0.1:8000/health` (the image
  has no curl), with an interval and start period in the style of the other services.
- `restart: unless-stopped`, memory limit `2g` (STACK.md §4).

`tests/test_compose.py`: the "no host ports" test becomes "only the api publishes a port, on
127.0.0.1:8000"; a new test checks the api's command, image and `depends_on` conditions.
1.6's note ("each adds the `depends_on` when it lands: 2.7, 4.2, 7.1") is satisfied here.

### Dependencies

`fastapi` and `uvicorn` (STACK.md: FastAPI). Not `fastapi[standard]`: the CLI and extras are
unused. `httpx` for `TestClient` is already a dependency.

### Docs

- README: how to ask a question once `make up` is done (one `curl` example against
  `127.0.0.1:8000/ask`).
- `.archify/` diagram: only if it does not already show `api` → `retriever`/`grounding`; the
  builder checks.
- No new settings, so `.env.example` is unchanged.

## Tests

`tests/api/test_app.py` (no network, no Postgres needed unless the builder chooses the real
retriever on the shared testcontainer):

- A question the fake retriever and answerer answer → `200` with the sentences and citation
  fields above.
- A refusal → `200`, empty sentences, refusal message, closing.
- The question reaches the retriever and the answerer stripped.
- `422` for: missing field, empty, blank, 1001 characters, NUL or another control character,
  non-string, extra field; the question text is not in the `422` body.
- `503` with the fixed body for `AnswerGenerationError`, `EmbeddingError`, `OperationalError`; the
  log line names the part and the error class; the question text appears in no log line and no
  response for these failures.
- An unexpected exception whose message contains the question → `500` with the fixed body; the
  log line has the error class and raise location, and the question is in no log line.
- The API's embed client makes one attempt with the 10 s timeout (an embed outage is one failed
  request, then `503`).
- `GET /health` → `200 {"status": "ok"}`.
- Startup wiring: the app built from `Settings` through the real `from_settings` builders starts
  and shuts down cleanly (TEI clients closed).

`tests/storage/test_database.py`: `create_database_engine` hides parameters and pre-pings.

`tests/e2e/test_ask_end_to_end.py` (`e2e` marker, `make test-e2e` on a running stack):

- Ingests the fixture handbook under a unique policy name, as the 2.8 e2e test does, sharing its
  helpers (move them to a shared module in `tests/e2e/`, not copy them), and cleans up the same way.
- Answered: "How many days of annual leave do I get?" → at least one sentence, and some sentence
  cites a section whose `section_path` ends in `"3.1 Annual leave"`. Not tied to the run's policy
  name: an identical copy of the handbook ingested earlier by hand ranks the same and may be
  cited instead.
- Refused: a question the handbook does not cover (e.g. company car or pet policy; the builder
  checks `tests/fixtures/make_handbook.py`) → no sentences, refusal message.
- Both through `httpx` against `http://127.0.0.1:8000`, timeout above `ANSWER_TIMEOUT_SECONDS`.
- Other policies already in the dev database may also be retrieved; the asserts only need the
  run's own handbook to be cited, never that it is the only one.

If the real model's quotes fail the match so often that the answered case refuses, a 4.1 prompt
or schema-description fix is made in this task (it is what 4.1 deferred here), recorded in the log
line. The quote-match rule itself (`grounding/quote_match.py`) is never loosened in this task: it
is the product's safety guarantee. If a prompt fix is not enough, stop and report to the owner
with the failing quotes; the task is blocked, not shipped with a known failure.

## Out of scope

- The agent loop and its LLM-call cap (6.1); evals and timing against 25 s (5.1); UI (7.1);
  tracing (8.1).
- Authentication, rate limiting, CORS: the port is loopback only, and the UI calls it server-side.
- Upload endpoint (7.1 queues uploads), streaming, async rewrites of the clients, retries,
  answer caching, a readiness endpoint that probes dependencies.
- Concurrency tuning: Ollama answers one question at a time (`OLLAMA_NUM_PARALLEL=1`), so
  concurrent requests queue; acceptable for a single-user demo.

## Builder's calls

- The lifespan mechanism and the test seam (above).
- Health check interval, timeout and start period.
- Helper names, log event wording, the e2e refusal question.

## Calls I made (owner, please check)

- Backend failures are `503` with one fixed, non-revealing message; rerank failure stays a
  silent fallback; anything else is a `500`.
- Refusal is a `200`, not a `404` or `422`.
- Response body is 4.1's `GroundedAnswer` unchanged, no extra wrapper or `answered` flag (a client
  checks `refusal_message` or empty `sentences`).
- Question limit 1–1000 characters after stripping; control characters rejected.
- The question is never logged or echoed, including in `422` bodies and `500` logs (no full
  tracebacks for unexpected errors, only class and raise location).
- The question's embed call gets one attempt and a 10 s timeout, as an API constant, not a setting.
- The e2e answered case checks the cited section, not the policy name.
- Quote match is never loosened to make the real model pass; if a prompt fix fails, the task stops.
- `/health` is liveness only.
- No auth, since the port is bound to `127.0.0.1`.
- Engine construction moves to `storage/database.py` so the API and worker share it.
- Service runs `python -m hrcheck.api` (uvicorn inside), not the `uvicorn` CLI, so settings and
  logging are set up before the server starts.
