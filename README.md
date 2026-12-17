# hrcheck

A self-hosted HR policy assistant that answers **only** from your company's own HR policies, with a citation on every sentence.

> **Status:** early scaffolding. The stack is locked ([STACK.md](STACK.md)); the features below are the v1 goal and are being built in the order listed in [STACK.md §8](STACK.md#8-build-order); progress is tracked in [PROGRESS.md](PROGRESS.md).

## What it does

- **Cites every sentence:** document, section, page and the exact quote it relies on.
- **Refuses instead of guessing:** if no policy supports an answer, it says *"not covered in your HR policies"*.
- **Answers for the person asking:** policy chunks are tagged by country and employee group and filtered by the user's profile.
- **Flags policy conflicts:** e.g. the handbook says 20 days of leave, the leave policy says 22; both are cited.
- **Stays in its lane:** every answer ends with "for your specific case, contact HR". Personnel files, salaries and individual employee records are never indexed.

## How answers stay grounded

1. The LLM returns structured JSON in which each sentence names the chunk it cites and quotes it.
2. **Quote match:** the quote must appear word for word in the cited chunk, or the sentence is dropped.
3. **Support check:** HHEM-2.1-Open scores whether the quote supports the sentence, or the sentence is dropped.
4. If no sentence survives, the assistant refuses.

The LLM drafts; deterministic code decides what reaches the user.

## Stack

Everything runs locally in Docker Compose, with no hosted LLM APIs:
Ollama (`qwen3.5:9b`), `bge-m3` embeddings and `gte-reranker-modernbert-base` via TEI, Docling for PDF parsing, Postgres + pgvector for hybrid search, Celery + Redis, LangGraph + LangChain, FastAPI, Streamlit, Langfuse and DeepEval.

[STACK.md](STACK.md) has every pick, the reasoning behind it, the hardware budget and the pre-agreed fallbacks.

## Getting started

Requirements:

- [uv](https://docs.astral.sh/uv/)
- Native Docker Engine, not Docker Desktop (the Makefile pins `DOCKER_CONTEXT=default`)
- An NVIDIA GPU with 8 GB of VRAM for the local LLM

```bash
make install   # dependencies + git hooks (prek)
make format    # ruff format + autofix
make lint      # every pre-commit hook on all files: lint, types, tests, workflows, image (same as CI)
make test      # pytest
make test-e2e  # end-to-end tests against the running stack (after make up)
make image     # build the shared app image
make up        # start every service, wait until all are healthy (first run pulls ~9 GB of models)
make down      # stop every service; volumes (database, models, uploads) are kept
make ingest FILE=leave.pdf METADATA=leave.json  # queue a policy document (stack must be up)
```

### Loading a policy document

`make ingest` checks the metadata and the file, stores the file in the `uploads` volume and queues
it for the worker. It prints the upload and job IDs; follow the job with
`docker compose logs -f worker`, where it ends with `ingest finished` or `ingest rejected` and the
reason. Both files must be readable by uid 1000 (the containers' `app` user).

The metadata file says who the policy covers:

```json
{
  "policy_name": "Employee handbook",
  "version": "2026-01",
  "effective_date": "2026-01-01",
  "country": "AE",
  "employee_groups": ["everyone"]
}
```

`country` is an ISO 3166 two-letter code. `employee_groups` is `everyone` alone, or any of
`full_time`, `part_time`, `contractor`, `manager`. Queuing the same `policy_name` and `version`
again replaces that version.

## Project layout

```text
src/hrcheck/   application package (layers enforced by import-linter, see pyproject.toml)
tests/         pytest suite
.archify/      architecture diagrams
STACK.md       locked stack and design decisions
PROGRESS.md    build progress and change log
```

Code quality is enforced by ruff (all rules), ty, import-linter and pytest, run on every commit by prek and in CI.
