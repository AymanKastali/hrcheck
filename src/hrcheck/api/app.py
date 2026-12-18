"""The HTTP API: `POST /ask` answers one HR question with cited sentences or a refusal.

The question can describe a person, so it never reaches a log line or an error body: not in a
`422`, not in a `503` or `500` log line, and no traceback (which can quote it) is logged.
"""

import time
import traceback
from contextlib import asynccontextmanager
from functools import partial
from http import HTTPStatus
from typing import TYPE_CHECKING, Annotated

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy.exc import OperationalError

from hrcheck.embedding import EmbeddingError
from hrcheck.grounding.grounded_answer import AnswerGenerationError, GroundedAnswer

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Awaitable, Callable
    from contextlib import AbstractContextManager

    from fastapi import Response

    from hrcheck.api.services import AskServices

UNAVAILABLE_MESSAGE = "The HR assistant is temporarily unavailable. Try again in a minute."
INTERNAL_ERROR_MESSAGE = "Internal error."
# Far above any real HR question, and keeps the prompt inside the context next to 6 sections.
MAX_QUESTION_LENGTH = 1000
# Control characters other than tab, line feed and carriage return; Postgres rejects NUL.
NO_CONTROL_CHARACTERS_PATTERN = r"^[^\x00-\x08\x0b\x0c\x0e-\x1f\x7f]*$"
# The outside services an answer needs, by the error each raises, named for the log line.
UNAVAILABLE_PART_BY_ERROR: dict[type[Exception], str] = {
    AnswerGenerationError: "answer_model",
    EmbeddingError: "embed",
    OperationalError: "database",
}
# Only these fields of a validation error: `input` and `ctx` can hold the question.
VALIDATION_ERROR_FIELDS = ("loc", "msg", "type")

logger = structlog.get_logger(__name__)


class AskRequest(BaseModel):
    """One HR question."""

    model_config = ConfigDict(extra="forbid")

    question: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=MAX_QUESTION_LENGTH,
            pattern=NO_CONTROL_CHARACTERS_PATTERN,
        ),
    ]


def create_app(open_services: Callable[[], AbstractContextManager[AskServices]]) -> FastAPI:
    """The API, which opens its services with `open_services` at startup and closes them at
    shutdown."""

    @asynccontextmanager
    async def open_services_while_running(app: FastAPI) -> AsyncGenerator[None]:
        with open_services() as services:
            app.state.services = services
            yield

    app = FastAPI(title="hrcheck", lifespan=open_services_while_running)
    app.middleware("http")(_answer_unexpected_errors_with_500)
    app.exception_handler(RequestValidationError)(_validation_errors_without_input)
    for error_class, part in UNAVAILABLE_PART_BY_ERROR.items():
        app.exception_handler(error_class)(partial(_unavailable, part=part))
    app.post("/ask")(_ask)
    app.get("/health")(_health)
    return app


# Sync: the retriever and answerer block, so FastAPI runs this in its thread pool.
def _ask(ask_request: AskRequest, request: Request) -> GroundedAnswer:
    services: AskServices = request.app.state.services
    started = time.perf_counter()
    sections = services.retriever.invoke(ask_request.question)
    answer = services.answerer.answer(ask_request.question, sections)
    duration_seconds = time.perf_counter() - started
    is_refused = answer.refusal_message is not None
    logger.info("question answered", duration_seconds=duration_seconds, refused=is_refused)
    return answer


def _health() -> dict[str, str]:
    # Liveness only: probing Ollama on every check would keep waking the model.
    return {"status": "ok"}


async def _answer_unexpected_errors_with_500(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    # A middleware, not an `Exception` handler: Starlette re-raises after that handler, and the
    # server would then log the traceback.
    try:
        return await call_next(request)
    except Exception as error:  # noqa: BLE001 - every unexpected error becomes a 500
        logger.error(  # noqa: TRY400 - the traceback can quote the question
            "request failed", error=type(error).__name__, raised_at=_raise_location(error)
        )
        return JSONResponse(
            {"detail": INTERNAL_ERROR_MESSAGE}, status_code=HTTPStatus.INTERNAL_SERVER_ERROR
        )


def _raise_location(error: Exception) -> str:
    innermost_frame = traceback.extract_tb(error.__traceback__)[-1]
    return f"{innermost_frame.filename}:{innermost_frame.lineno}"


async def _validation_errors_without_input(
    request: Request,  # noqa: ARG001 - Starlette's handler signature
    error: RequestValidationError,
) -> JSONResponse:
    errors_without_input = [
        {field: validation_error[field] for field in VALIDATION_ERROR_FIELDS}
        for validation_error in error.errors()
    ]
    return JSONResponse(
        {"detail": errors_without_input}, status_code=HTTPStatus.UNPROCESSABLE_CONTENT
    )


async def _unavailable(
    request: Request,  # noqa: ARG001 - Starlette's handler signature
    error: Exception,
    *,
    part: str,
) -> JSONResponse:
    logger.warning("answer part unavailable", part=part, error=type(error).__name__)
    return JSONResponse({"detail": UNAVAILABLE_MESSAGE}, status_code=HTTPStatus.SERVICE_UNAVAILABLE)
