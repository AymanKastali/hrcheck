# Stack rule: native Docker Engine, never Docker Desktop.
export DOCKER_CONTEXT := default

.PHONY: install format lint test check image

install:  ## Install all dependencies and the git hooks
	uv sync --all-groups
	uv run prek install

format:
	uv run ruff format
	uv run ruff check --fix

lint:  ## Every check in .pre-commit-config.yaml, the single source of truth (also run by CI)
	uv run prek run --all-files --show-diff-on-failure

test:
	uv run pytest

check: lint test

image:  ## Build the shared app image
	docker build -t hrcheck:dev .
