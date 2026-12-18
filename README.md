# hrcheck

A self-hosted HR policy assistant that answers **only** from your company's own HR policies, with a citation on every sentence.

> **Status:** early scaffolding. The stack is locked ([STACK.md](STACK.md)); the features below are the v1 goal and are being built in the order listed in [STACK.md §8](STACK.md#8-build-order); progress is tracked in [PROGRESS.md](PROGRESS.md).

## What it does

- **Cites every sentence:** document, section, page and the exact quote it relies on.
- **Refuses instead of guessing:** if no policy supports an answer, it says *"not covered in your HR policies"*.
- **Stays in its lane:** every answer ends with "for your specific case, contact HR". Upload policies only: never personnel files, salaries or individual employee records.

## How answers stay grounded

1. The LLM returns structured JSON in which each sentence names the chunk it cites and quotes it.
2. **Quote match:** the quote must appear word for word in the cited chunk, or the sentence is dropped.
3. If no sentence survives, the assistant refuses.

The LLM drafts; deterministic code decides what reaches the user.

## Stack

Everything runs locally in Docker Compose, with no hosted LLM APIs:
Ollama (`qwen3.5:9b`), `bge-m3` embeddings and `gte-reranker-modernbert-base` via TEI, Docling for PDF parsing, Postgres + pgvector for hybrid search, Celery + Redis, LangGraph + LangChain, FastAPI, Streamlit and Langfuse.

[STACK.md](STACK.md) has every pick, the reasoning behind it, the hardware budget and the pre-agreed fallbacks.

## Getting started

Requirements:

- [uv](https://docs.astral.sh/uv/)
- Native Docker Engine, not Docker Desktop (the Makefile pins `DOCKER_CONTEXT=default`)
- An NVIDIA GPU with 8 GB of VRAM for the local LLM

```bash
make install   # dependencies + git hooks (prek)
make format    # ruff format + autofix
make lint      # every commit and push hook on all files: lint, types, tests, workflows (same as CI)
make test      # pytest
make test-e2e  # end-to-end tests against the running stack (after make up)
make image     # build the shared app image
make up        # start every service, wait until all are healthy (first run pulls ~9 GB of models)
make down      # stop every service; volumes (database, models, uploads) are kept
make ingest FILE=leave.pdf METADATA=leave.json  # queue a policy document (stack must be up)
make ingest-samples  # queue the sample policies in policies/ (stack must be up)
```

### Loading a policy document

Five sample policies for a fictional UAE employer are in `policies/`; load them with
`make ingest-samples` (see [policies/README.md](policies/README.md)).

`make ingest` checks the metadata and the file, stores the file in the `uploads` volume and queues
it for the worker. It prints the upload and job IDs; follow the job with
`docker compose logs -f worker`, where it ends with `ingest finished` or `ingest rejected` and the
reason. Both files must be readable by uid 1000 (the containers' `app` user).

The metadata file names the policy:

```json
{
  "policy_name": "Employee handbook"
}
```

Queuing the same `policy_name` again replaces that document.

### Asking a question

Once `make up` is done, the API listens on `127.0.0.1:8000` (this machine only):

```bash
curl -s 127.0.0.1:8000/ask -H 'content-type: application/json' \
  -d '{"question": "How many days of annual leave do I get?"}'
```

The answer is a list of `sentences`, each with the exact policy `quote` it rests on and where that
quote is (`policy_name`, `section_path`, pages), then a `closing`. When no policy covers the
question, `sentences` is empty and `refusal_message` says so. A `503` means the model, the embed
service or the database is down; try again in a minute. `make up` returns once the answer model
is loaded, and it stays loaded until `make down`.

## Project layout

```text
src/hrcheck/   application package (layers enforced by import-linter, see pyproject.toml)
tests/         pytest suite
.archify/      architecture diagrams
STACK.md       locked stack and design decisions
PROGRESS.md    build progress and change log
```

Code quality is enforced by ruff (all rules), ty, import-linter and pytest, run by prek (fast checks on every commit, tests on every push) and in CI, which also builds the app image.
