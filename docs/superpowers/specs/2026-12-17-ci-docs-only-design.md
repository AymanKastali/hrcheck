# CI: skip the slow checks on docs-only pull requests

Not a build-order task; a CI speed-up asked for by the owner.

## Why

CI runs `make lint`, every pre-commit hook on every file, for every pull request. A PR that only touches Markdown (a PROGRESS.md log line, a spec) still runs the test suite (Postgres testcontainer, Docling models) and the app image build, about 3.5 minutes for nothing those checks can catch.

## Goal

A pull request whose changed files are all Markdown (`*.md`) or under `docs/` runs every hook except `pytest` and `docker-build`. Any other PR, and every push to `main`, runs everything as today.

## What gets built

- **`.github/workflows/ci.yml`**:
  - `actions/checkout` with `fetch-depth: 2`: the merge commit and its first parent.
  - On `pull_request` only, a step lists the files changed between the merge commit and its first parent (`--no-renames`, so a move lists both paths) and sets `docs_only=true` only when the list is non-empty and every file matches `\.md$` or `^docs/`. A failed diff fails the step.
  - `make lint` gets `SKIP: pytest,docker-build` when `docs_only` is true (prek honors `SKIP`, like pre-commit), empty otherwise.

## How it is checked

- `actionlint` (a hook) passes on the workflow, shellcheck included.
- Locally: `SKIP=pytest,docker-build uv run prek run --all-files` shows both hooks `Skipped`.
- This PR changes `ci.yml`, so its own CI runs in full. The next docs-only PR shows `pytest` and `app image builds` as `Skipped` in the CI log and finishes faster.

## Non-goals

- Skipping the whole job on docs-only PRs (`paths-ignore`): a skipped required check blocks the PR if `check` becomes required on `main`.
- Per-hook path filtering for code PRs.

## Decisions

- Doc patterns are `*.md` anywhere and `docs/`. The image copies the whole repo, but the only Markdown that feeds a build is README.md (package metadata), and CI's `uv sync` still builds the project, so a broken README is still caught.
- Pushes to `main` always run everything, so `main` is fully checked after every merge.
