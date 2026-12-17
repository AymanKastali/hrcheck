# One image shared by every Python service (api, worker, ui, migrate, evals); Compose sets the command.
FROM ghcr.io/astral-sh/uv:0.13.7 AS uv

FROM python:3.14-slim-trixie AS builder
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# Dependencies first, so code changes don't invalidate the dependency layer.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-dev --no-install-project
COPY . .
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-editable

FROM python:3.14-slim-trixie
RUN useradd --create-home --uid 1000 app
COPY --from=builder --chown=app:app /app/.venv /app/.venv
# The alembic CLI reads [tool.alembic] from pyproject.toml in the working directory.
COPY --from=builder /app/pyproject.toml /app/pyproject.toml
ENV PATH="/app/.venv/bin:$PATH"
WORKDIR /app
# A new named volume takes the owner of the directory it is mounted on; without these, the
# worker's uploads and model volumes would be root-owned and unwritable for app.
RUN mkdir -p /uploads /home/app/.cache/huggingface \
    && chown app:app /uploads /home/app/.cache /home/app/.cache/huggingface
USER app
