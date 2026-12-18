# Stack rule: native Docker Engine, never Docker Desktop.
export DOCKER_CONTEXT := default

# $(abspath) splits a path at spaces, so relative paths are prefixed by hand.
absolute_path = $(if $(filter /%,$(firstword $(1))),$(1),$(CURDIR)/$(1))

.PHONY: install format lint test test-e2e image up down ingest ingest-samples

install:  ## Install all dependencies and the git hooks
	uv sync --all-groups
	uv run prek install

format:
	uv run ruff format
	uv run ruff check --fix

lint:  ## Every check in .pre-commit-config.yaml, commit and push hooks (tests included), the single source of truth (also run by CI)
	uv run prek run --all-files --show-diff-on-failure
	uv run prek run --all-files --show-diff-on-failure --hook-stage pre-push

test:
	uv run pytest

test-e2e:  ## End-to-end tests against the running stack (run make up first)
	uv run pytest -m e2e

image:  ## Build the shared app image
	docker build -t hrcheck:dev .

up:  ## Build, start every service and wait until all are healthy (fails if one is not; first run pulls ~9 GB of models)
	docker compose up --build --detach --wait

down:  ## Stop and remove the containers; volumes (database, models, uploads) are kept
	docker compose down

ingest:  ## Queue a policy document for ingestion: make ingest FILE=leave.pdf METADATA=leave.json (stack must be up)
	$(if $(and $(FILE),$(METADATA)),,$(error usage: make ingest FILE=<document> METADATA=<metadata.json>))
	@# Docker would create a missing path as a root-owned directory on the host.
	@test -f "$(call absolute_path,$(FILE))" || { echo "make ingest: $(FILE) is not a file" >&2; exit 1; }
	@test -f "$(call absolute_path,$(METADATA))" || { echo "make ingest: $(METADATA) is not a file" >&2; exit 1; }
	docker compose run --rm --no-deps \
		-v "$(call absolute_path,$(FILE))":/ingest/document:ro \
		-v "$(call absolute_path,$(METADATA))":/ingest/metadata.json:ro \
		worker python -m hrcheck.worker.queue_ingest /ingest/document /ingest/metadata.json

ingest-samples:  ## Queue every sample policy in policies/ (stack must be up); stops at the first failure
	@for pdf in policies/*.pdf; do \
		$(MAKE) --no-print-directory ingest FILE="$$pdf" METADATA="$${pdf%.pdf}.json" || exit 1; \
	done
