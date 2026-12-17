"""The metadata uploaded with each policy document, checked before it is parsed or stored."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints, ValidationError

type PolicyName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]


class DocumentMetadata(BaseModel):
    """Upload form input, so `policy_name` is trimmed rather than rejected."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    policy_name: PolicyName


def invalid_metadata_message(error: ValidationError) -> str:
    """Name the fields that failed, never their values: pydantic's own message repeats them."""
    failures = error.errors(include_input=False, include_url=False)
    fields = ", ".join(_field_location(failure["loc"]) for failure in failures)
    return f"invalid metadata: {fields}"


def _field_location(location: tuple[int | str, ...]) -> str:
    # An empty location means the payload as a whole, such as a string instead of an object.
    return ".".join(str(part) for part in location) or "(whole payload)"
