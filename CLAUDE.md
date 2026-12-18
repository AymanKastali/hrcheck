<!-- markdownlint-disable MD013 -->

# hrcheck

Self-hosted HR policy assistant: answers only from the company's own HR policies, with a citation
on every sentence, and refuses when no policy supports an answer. See [README.md](README.md) for
the product and [STACK.md](STACK.md) for the locked stack.

## Read before changing anything

- [STACK.md](STACK.md): the stack is **locked**. Change a pick only through its §6 fallbacks.
- [PROGRESS.md](PROGRESS.md): build order and which task is next.
- `.archify/`: architecture diagrams; the import-linter layers in `pyproject.toml` follow them.

## Commands

```bash
make install   # deps + git hooks (prek): fast checks on commit, pytest on push
make format    # ruff format + autofix
make lint      # every pre-commit hook on all files, same as CI: ruff, ty, import-linter, pytest, actionlint
make test      # pytest (unit + Postgres via testcontainers; e2e excluded)
make up        # whole stack, waits until healthy; make test-e2e needs it
make down      # stop; volumes are kept
```

`make lint` is the gate: run it before claiming a task is done. Hooks no longer build the image, so
also run `make image` when the Dockerfile, `pyproject.toml`, `uv.lock` or `src/` change.

## Layout and rules

- **Production-ready code only.** Every change (logging, config, features, tests) needs safe
  defaults, no secrets in output, settings where operators need them, errors surfaced, and tests.

- `src/hrcheck/` layers, highest first: `ui | api | worker` → `agent` → `grounding | retriever |
  ingestion` → `storage`. Siblings never import each other; import-linter enforces it.
- Python 3.14, ruff with **all** rules, ty with warnings as errors. Fix the code, don't add ignores.
- Settings come from env via `hrcheck.settings.Settings`; add new ones to `.env.example`.
- Schema changes go through Alembic migrations in `src/hrcheck/storage/migrations/versions/`.
- Tests live in `tests/`, mirroring `src/`. Stack-dependent tests are marked `e2e`.
- Docker: native Docker Engine only (`DOCKER_CONTEXT=default`), never Docker Desktop.
- Never index or log personnel files, salaries or individual employee records.
- Never read or print `.env`; it holds real secrets. Use `.env.example`.

## Task workflow

- **One task, one branch, one PR.** Each task from [PROGRESS.md](PROGRESS.md) gets its own branch
  from `main`; never mix tasks on a branch. Name the task ID in the PR title.
- **Commit and push once, when the feature is done locally.** Don't commit, push or open the PR
  until the whole feature works and `make lint` passes; that includes specs and plans. Then
  commit and push all of it at once.
  Each push runs the full test suite and CI.
- **Update PROGRESS.md on the task's branch.** Tick the task and add its log line in a commit on
  the same branch as the work, not in a follow-up PR.
- **Clean-code review before merge, source code only.** If the branch changes `src/`, once
  `make lint` passes, ask the owner to run `/clean-code:review <changed src files> --fix` (clean-code
  plugin v0.7.0; only the owner can start it). List the files with
  `git diff --name-only main...HEAD -- src/`, so no docs, tests or config are reviewed. `--fix`
  edits the working tree without committing: run `make lint`, commit the fixes as new commits on
  the same branch, and only then ask for the merge. Branches that don't touch `src/` skip the review.
- **Never merge without the owner's explicit go for that PR.** No `gh pr merge`, no GitHub MCP
  merge, no local merge into `main`. Stop once CI passes and report the PR link and status.
  Approval to merge one PR never covers another.
