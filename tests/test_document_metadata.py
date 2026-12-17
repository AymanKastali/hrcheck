import pytest
from pydantic import ValidationError

from hrcheck.document_metadata import DocumentMetadata, invalid_metadata_message


def test_policy_name_is_trimmed() -> None:
    metadata = DocumentMetadata.model_validate({"policy_name": "  Leave policy  "})

    assert metadata.policy_name == "Leave policy"


def test_json_round_trip() -> None:
    metadata = DocumentMetadata(policy_name="Leave policy")

    assert DocumentMetadata.model_validate_json(metadata.model_dump_json()) == metadata


@pytest.mark.parametrize("policy_name", ["   ", "x" * 201])
def test_invalid_policy_name_is_rejected(policy_name: str) -> None:
    with pytest.raises(ValidationError) as caught:
        DocumentMetadata.model_validate({"policy_name": policy_name})

    assert caught.value.errors()[0]["loc"][0] == "policy_name"


def test_extra_field_is_rejected() -> None:
    with pytest.raises(ValidationError) as caught:
        DocumentMetadata.model_validate({"policy_name": "Leave policy", "salary_band": "B"})

    assert caught.value.errors()[0]["loc"][0] == "salary_band"


def test_invalid_metadata_message_names_fields_but_not_values() -> None:
    with pytest.raises(ValidationError) as raised:
        DocumentMetadata.model_validate({"policy_name": "", "SECRET-NAME": 1})

    assert invalid_metadata_message(raised.value) == "invalid metadata: policy_name, SECRET-NAME"


def test_invalid_metadata_message_names_the_whole_payload_when_it_is_not_an_object() -> None:
    with pytest.raises(ValidationError) as raised:
        DocumentMetadata.model_validate_json("not json")

    assert invalid_metadata_message(raised.value) == "invalid metadata: (whole payload)"
