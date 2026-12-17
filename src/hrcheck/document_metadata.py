"""The metadata uploaded with each policy document, validated before anything is parsed or stored.

Answers are filtered by the asker's country and employee group, so a wrong or misspelled tag
silently hides a document from the people it covers. This is the one place that checks them.
"""

from datetime import date
from enum import StrEnum
from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    field_validator,
)
from pydantic_extra_types.country import CountryAlpha2

type PolicyName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]
type PolicyVersion = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)
]


class EmployeeGroup(StrEnum):
    """`everyone` stands alone and covers every group, including ones added later."""

    EVERYONE = "everyone"
    FULL_TIME = "full_time"
    PART_TIME = "part_time"
    CONTRACTOR = "contractor"
    MANAGER = "manager"


class DocumentMetadata(BaseModel):
    """Upload form input, so `policy_name` and `version` are trimmed rather than rejected."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    policy_name: PolicyName
    version: PolicyVersion
    effective_date: date
    country: CountryAlpha2
    employee_groups: frozenset[EmployeeGroup] = Field(min_length=1)

    @field_validator("employee_groups")
    @classmethod
    def _reject_everyone_with_other_groups(
        cls, groups: frozenset[EmployeeGroup]
    ) -> frozenset[EmployeeGroup]:
        includes_everyone = EmployeeGroup.EVERYONE in groups
        names_other_groups = len(groups) > 1
        if includes_everyone and names_other_groups:
            message = "`everyone` cannot be combined with other groups"
            raise ValueError(message)
        return groups


def invalid_metadata_message(error: ValidationError) -> str:
    """Name the fields that failed, never their values: pydantic's own message repeats them."""
    failures = error.errors(include_input=False, include_url=False)
    fields = ", ".join(_field_location(failure["loc"]) for failure in failures)
    return f"invalid metadata: {fields}"


def _field_location(location: tuple[int | str, ...]) -> str:
    # An empty location means the payload as a whole, such as a string instead of an object.
    return ".".join(str(part) for part in location) or "(whole payload)"
