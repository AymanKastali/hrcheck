from datetime import date

import pytest
from pydantic import ValidationError

from hrcheck.document_metadata import DocumentMetadata, EmployeeGroup, invalid_metadata_message


def valid_input() -> dict[str, object]:
    return {
        "policy_name": "Leave policy",
        "version": "v3",
        "effective_date": "2026-01-01",
        "country": "AE",
        "employee_groups": ["full_time", "part_time"],
    }


def test_valid_metadata_is_parsed() -> None:
    metadata = DocumentMetadata.model_validate(valid_input())

    assert metadata.policy_name == "Leave policy"
    assert metadata.version == "v3"
    assert metadata.effective_date == date(2026, 1, 1)
    assert metadata.country == "AE"
    assert metadata.employee_groups == frozenset({EmployeeGroup.FULL_TIME, EmployeeGroup.PART_TIME})


def test_names_are_trimmed() -> None:
    padded = {**valid_input(), "policy_name": "  Leave policy  ", "version": " v3 "}

    metadata = DocumentMetadata.model_validate(padded)

    assert metadata.policy_name == "Leave policy"
    assert metadata.version == "v3"


def test_json_round_trip() -> None:
    metadata = DocumentMetadata.model_validate(valid_input())

    assert DocumentMetadata.model_validate_json(metadata.model_dump_json()) == metadata
    assert DocumentMetadata.model_validate(metadata.model_dump()) == metadata


def test_duplicate_groups_collapse() -> None:
    duplicated = {**valid_input(), "employee_groups": ["manager", "manager"]}

    metadata = DocumentMetadata.model_validate(duplicated)

    assert metadata.employee_groups == frozenset({EmployeeGroup.MANAGER})


def test_everyone_alone_is_accepted() -> None:
    for_everyone = {**valid_input(), "employee_groups": ["everyone"]}

    metadata = DocumentMetadata.model_validate(for_everyone)

    assert metadata.employee_groups == frozenset({EmployeeGroup.EVERYONE})


def test_future_effective_date_is_accepted() -> None:
    published_early = {**valid_input(), "effective_date": "2030-01-01"}

    metadata = DocumentMetadata.model_validate(published_early)

    assert metadata.effective_date == date(2030, 1, 1)


def test_lowercase_country_is_uppercased() -> None:
    lowercase = {**valid_input(), "country": "ae"}

    metadata = DocumentMetadata.model_validate(lowercase)

    assert metadata.country == "AE"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("policy_name", "   "),
        ("policy_name", "x" * 201),
        ("version", ""),
        ("version", "x" * 51),
        ("effective_date", "2026-02-30"),
        ("effective_date", "next week"),
        ("country", "XX"),
        ("employee_groups", []),
        ("employee_groups", ["intern"]),
        ("employee_groups", [" manager"]),
        ("employee_groups", ["Manager"]),
        ("employee_groups", ["everyone", "manager"]),
    ],
)
def test_invalid_metadata_is_rejected(field: str, value: object) -> None:
    with pytest.raises(ValidationError) as caught:
        DocumentMetadata.model_validate({**valid_input(), field: value})

    assert caught.value.errors()[0]["loc"][0] == field


def test_extra_field_is_rejected() -> None:
    with pytest.raises(ValidationError) as caught:
        DocumentMetadata.model_validate({**valid_input(), "salary_band": "B"})

    assert caught.value.errors()[0]["loc"][0] == "salary_band"


def test_metadata_is_read_only() -> None:
    metadata = DocumentMetadata.model_validate(valid_input())

    with pytest.raises(ValidationError):
        metadata.version = "v4"  # ty: ignore[invalid-assignment]


def test_invalid_metadata_message_names_fields_but_not_values() -> None:
    secret_value = "SECRET-NAME"
    metadata = valid_input() | {"country": secret_value, "version": ""}

    with pytest.raises(ValidationError) as raised:
        DocumentMetadata.model_validate(metadata)

    assert invalid_metadata_message(raised.value) == "invalid metadata: version, country"


def test_invalid_metadata_message_names_the_whole_payload_when_it_is_not_an_object() -> None:
    with pytest.raises(ValidationError) as raised:
        DocumentMetadata.model_validate_json("not json")

    assert invalid_metadata_message(raised.value) == "invalid metadata: (whole payload)"
