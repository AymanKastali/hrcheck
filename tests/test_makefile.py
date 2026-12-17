"""`make ingest` checks its arguments and hands both files to the queue command read-only."""

import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).parents[1]
INGEST_USAGE = "usage: make ingest FILE=<document> METADATA=<metadata.json>"


def run_make(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - fixed arguments from these tests
        ["make", "--no-print-directory", *arguments],  # noqa: S607 - make from PATH
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    "arguments",
    [(), ("FILE=leave.pdf",), ("METADATA=leave.json",)],
    ids=["nothing given", "metadata missing", "file missing"],
)
def test_ingest_without_both_files_prints_usage(arguments: tuple[str, ...]) -> None:
    # -n: had the check passed, make would only print the docker command, never run it.
    result = run_make("-n", "ingest", *arguments)

    assert result.returncode != 0
    assert INGEST_USAGE in result.stderr


def test_ingest_mounts_both_files_read_only() -> None:
    result = run_make("-n", "ingest", "FILE=my docs/leave.pdf", "METADATA=meta.json")

    assert result.returncode == 0, result.stderr
    assert "docker compose run --rm --no-deps" in result.stdout
    assert f'"{REPO_ROOT}/my docs/leave.pdf":/ingest/document:ro' in result.stdout
    assert f'"{REPO_ROOT}/meta.json":/ingest/metadata.json:ro' in result.stdout
    queue_command = (
        "worker python -m hrcheck.worker.queue_ingest /ingest/document /ingest/metadata.json"
    )
    assert queue_command in result.stdout


def test_ingest_keeps_an_absolute_path_as_given() -> None:
    result = run_make("-n", "ingest", "FILE=/srv/hr docs/leave.pdf", "METADATA=meta.json")

    assert result.returncode == 0, result.stderr
    assert '"/srv/hr docs/leave.pdf":/ingest/document:ro' in result.stdout


@pytest.mark.parametrize(
    ("document_name", "metadata_name"),
    [("typo.pdf", "metadata.json"), ("handbook.pdf", "typo.json")],
    ids=["document missing", "metadata missing"],
)
def test_ingest_of_a_missing_file_stops_before_docker(
    tmp_path: Path, document_name: str, metadata_name: str
) -> None:
    (tmp_path / "handbook.pdf").write_bytes(b"%PDF-1.7")
    (tmp_path / "metadata.json").write_text("{}")
    document, metadata = tmp_path / document_name, tmp_path / metadata_name

    result = run_make("ingest", f"FILE={document}", f"METADATA={metadata}")

    assert result.returncode != 0
    assert "is not a file" in result.stderr
    # Docker would have created the missing path as a root-owned directory.
    assert not (tmp_path / "typo.pdf").exists()
    assert not (tmp_path / "typo.json").exists()
