"""The HTTP API: `POST /ask` answers one HR question with cited sentences or a refusal.

The question can describe a person, so it never reaches a log line or an error body: not in a
`422`, not in a `503` or `500` log line, and no traceback (which can quote it) is logged.
"""

import time
import traceback
from contextlib import asynccontextmanager
from dataclasses import dataclass
from functools import partial
from http import HTTPStatus
from types import MappingProxyType
from typing import TYPE_CHECKING, Annotated, Any, Final

import structlog
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy.exc import OperationalError
from starlette.middleware.base import BaseHTTPMiddleware

from hrcheck.api.services import QuestionAnswerer
from hrcheck.embedding import EmbeddingError
from hrcheck.grounding.grounded_answer import AnswerGenerationError, GroundedAnswer

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping
    from contextlib import AbstractContextManager

    from fastapi import Response


UNAVAILABLE_MESSAGE = "The HR assistant is temporarily unavailable. Try again in a minute."
INTERNAL_ERROR_MESSAGE = "Internal error."
# Far above any real HR question, and keeps the prompt inside the context next to 6 sections.
MAX_QUESTION_LENGTH = 1000
# Control characters other than tab, line feed and carriage return; Postgres rejects NUL.
NO_CONTROL_CHARACTERS_PATTERN = r"^[^\x00-\x08\x0b\x0c\x0e-\x1f\x7f]*$"

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class UnavailablePart:
    """An outside service an answer needs, as its failure is logged."""

    name: str
    # True when the error's message is built from an error class or HTTP status only, never text.
    message_is_loggable: bool


# By the error each part raises. OperationalError's message holds the SQL and the server's words.
UNAVAILABLE_PART_BY_ERROR: Final[Mapping[type[Exception], UnavailablePart]] = MappingProxyType(
    {
        AnswerGenerationError: UnavailablePart("answer_model", message_is_loggable=True),
        EmbeddingError: UnavailablePart("embed", message_is_loggable=True),
        OperationalError: UnavailablePart("database", message_is_loggable=False),
    }
)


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


def create_app(
    open_question_answerer: Callable[[], AbstractContextManager[QuestionAnswerer]],
) -> FastAPI:
    """The API, which opens its answerer with `open_question_answerer` at startup and closes it
    at shutdown."""

    @asynccontextmanager
    async def open_answerer_while_running(running_app: FastAPI) -> AsyncGenerator[None]:
        with open_question_answerer() as question_answerer:
            running_app.state.question_answerer = question_answerer
            yield

    app = FastAPI(title="hrcheck", lifespan=open_answerer_while_running)
    app.add_api_route("/ask", _ask, methods=["POST"])
    app.add_api_route("/health", _health, methods=["GET"])
    app.add_middleware(BaseHTTPMiddleware, dispatch=_answer_unexpected_errors_with_500)
    # The decorator form: `add_exception_handler` types every handler as taking any `Exception`.
    app.exception_handler(RequestValidationError)(_answer_validation_errors_without_input)
    for error_class, part in UNAVAILABLE_PART_BY_ERROR.items():
        app.exception_handler(error_class)(partial(_answer_unavailable_with_503, part=part))
    return app


def _running_answerer(request: Request) -> QuestionAnswerer:
    return request.app.state.question_answerer


# FastAPI reads this at runtime to pass the answerer `create_app` opened to each request.
RunningAnswerer = Annotated[QuestionAnswerer, Depends(_running_answerer)]


# Sync: the retriever and answerer block, so FastAPI runs this in its thread pool.
def _ask(ask_request: AskRequest, question_answerer: RunningAnswerer) -> GroundedAnswer:
    started = time.perf_counter()
    answer = question_answerer.answer(ask_request.question)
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


async def _answer_validation_errors_without_input(
    request: Request,  # noqa: ARG001 - Starlette's handler signature
    error: RequestValidationError,
) -> JSONResponse:
    errors_without_input = [_without_input(validation_error) for validation_error in error.errors()]
    return JSONResponse(
        {"detail": errors_without_input}, status_code=HTTPStatus.UNPROCESSABLE_CONTENT
    )


def _without_input(validation_error: Mapping[str, Any]) -> dict[str, Any]:
    # Not `input` or `ctx`: either can hold the question.
    location = validation_error["loc"]
    error_type = validation_error["type"]
    is_extra_field = error_type == "extra_forbidden"
    if is_extra_field:
        # The extra field's name is the caller's free text.
        location = location[:-1]
    return {"loc": location, "msg": validation_error["msg"], "type": error_type}


async def _answer_unavailable_with_503(
    request: Request,  # noqa: ARG001 - Starlette's handler signature
    error: Exception,
    *,
    part: UnavailablePart,
) -> JSONResponse:
    log_fields = {"part": part.name, "error": type(error).__name__}
    if part.message_is_loggable:
        log_fields["failure"] = str(error)
    logger.warning("answer part unavailable", **log_fields)
    return JSONResponse({"detail": UNAVAILABLE_MESSAGE}, status_code=HTTPStatus.SERVICE_UNAVAILABLE)
