# Stack rule: native Docker Engine, never Docker Desktop.
export DOCKER_CONTEXT := default

.PHONY: install format lint test image up down

install:  ## Install all dependencies and the git hooks
	uv sync --all-groups
	uv run prek install

format:
	uv run ruff format
	uv run ruff check --fix

lint:  ## Every check in .pre-commit-config.yaml (tests and image build included), the single source of truth (also run by CI)
	uv run prek run --all-files --show-diff-on-failure

test:
	uv run pytest

image:  ## Build the shared app image
	docker build -t hrcheck:dev .

up:  ## Build, start every service and wait until all are healthy (fails if one is not; first run pulls ~9 GB of models)
	docker compose up --build --detach --wait

down:  ## Stop and remove the containers; volumes (database, models, uploads) are kept
	docker compose down
