import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import Engine, delete, func, select, text
from sqlalchemy.exc import DataError, InvalidRequestError
from sqlalchemy.orm import Session
from structlog.testing import capture_logs

from hrcheck.document_metadata import DocumentMetadata, EmployeeGroup
from hrcheck.ingestion.splitting import Section
from hrcheck.storage.chunk_repository import save_document
from hrcheck.storage.models import EMBEDDING_DIMENSIONS, Chunk, Document

if TYPE_CHECKING:
    from collections.abc import Sequence

    from hrcheck.storage.chunk_repository import SectionToStore

LOCK_WAIT_TIMEOUT_SECONDS = 10.0
COUNT_SESSIONS_WAITING_ON_A_LOCK = text(
    "SELECT count(*) FROM pg_stat_activity"
    " WHERE wait_event_type = 'Lock' AND datname = current_database()"
)

ANNUAL_LEAVE = Section(("Leave", "Annual leave"), 3, 4, "Employees get 22 days.")
SICK_LEAVE = Section(("Leave", "Sick leave"), 5, 5, "Sick leave needs a note.")
PARENTAL_LEAVE = Section(("Leave", "Parental leave"), 6, 7, "Parents get 90 days.")


def leave_policy_metadata(**overrides: object) -> DocumentMetadata:
    fields = {
        "policy_name": "Leave policy",
        "version": "v1",
        "effective_date": date(2026, 1, 1),
        "country": "AE",
        "employee_groups": {EmployeeGroup.EVERYONE},
    } | overrides
    return DocumentMetadata.model_validate(fields)


def vectors_for(sections: Sequence[SectionToStore], value: float = 0.1) -> list[list[float]]:
    return [[value] * EMBEDDING_DIMENSIONS for _ in sections]


def chunks_of(session: Session, document_id: int) -> list[Chunk]:
    in_reading_order = (
        select(Chunk).where(Chunk.document_id == document_id).order_by(Chunk.position)
    )
    return list(session.scalars(in_reading_order))


def chunk_texts_of(session: Session, document_id: int) -> list[str]:
    return [chunk.text for chunk in chunks_of(session, document_id)]


def document_count(session: Session) -> int:
    return session.scalars(select(func.count()).select_from(Document)).one()


def test_saves_document_and_chunks_in_reading_order(session: Session) -> None:
    sections = [ANNUAL_LEAVE, SICK_LEAVE]

    document_id = save_document(session, leave_policy_metadata(), sections, vectors_for(sections))

    document = session.get_one(Document, document_id)
    assert (document.policy_name, document.version) == ("Leave policy", "v1")
    assert document.effective_date == date(2026, 1, 1)
    assert document.country == "AE"
    assert document.employee_groups == ["everyone"]
    chunks = chunks_of(session, document_id)
    assert [chunk.position for chunk in chunks] == [0, 1]
    assert chunks[0].section_path == ["Leave", "Annual leave"]
    assert (chunks[0].page_start, chunks[0].page_end) == (3, 4)
    assert chunks[0].text == ANNUAL_LEAVE.text
    assert len(chunks[0].embedding) == EMBEDDING_DIMENSIONS
    assert chunks[1].text == SICK_LEAVE.text


def test_employee_groups_are_stored_sorted(session: Session) -> None:
    metadata = leave_policy_metadata(
        employee_groups={EmployeeGroup.MANAGER, EmployeeGroup.FULL_TIME}
    )

    document_id = save_document(session, metadata, [ANNUAL_LEAVE], vectors_for([ANNUAL_LEAVE]))

    assert session.get_one(Document, document_id).employee_groups == ["full_time", "manager"]


def test_sections_without_pages_are_stored(session: Session) -> None:
    docx_section = Section(("Leave",), None, None, "Leave\nEveryone gets leave.")

    document_id = save_document(
        session, leave_policy_metadata(), [docx_section], vectors_for([docx_section])
    )

    chunk = chunks_of(session, document_id)[0]
    assert (chunk.page_start, chunk.page_end) == (None, None)


def test_saving_same_version_again_replaces_it(session: Session) -> None:
    # `ingested_at` is checked in the concurrency test; now() is fixed inside this transaction.
    first_sections = [ANNUAL_LEAVE, SICK_LEAVE]
    first_id = save_document(
        session, leave_policy_metadata(), first_sections, vectors_for(first_sections)
    )
    corrected = leave_policy_metadata(
        effective_date=date(2026, 2, 1), employee_groups={EmployeeGroup.FULL_TIME}
    )

    second_id = save_document(session, corrected, [PARENTAL_LEAVE], vectors_for([PARENTAL_LEAVE]))

    assert second_id == first_id
    assert document_count(session) == 1
    session.expire_all()
    document = session.get_one(Document, first_id)
    assert document.effective_date == date(2026, 2, 1)
    assert document.employee_groups == ["full_time"]
    assert chunk_texts_of(session, first_id) == [PARENTAL_LEAVE.text]


def test_other_version_is_stored_alongside(session: Session) -> None:
    v1_id = save_document(
        session, leave_policy_metadata(), [ANNUAL_LEAVE], vectors_for([ANNUAL_LEAVE])
    )

    v2_id = save_document(
        session, leave_policy_metadata(version="v2"), [SICK_LEAVE], vectors_for([SICK_LEAVE])
    )

    assert v2_id != v1_id
    assert chunk_texts_of(session, v1_id) == [ANNUAL_LEAVE.text]
    assert chunk_texts_of(session, v2_id) == [SICK_LEAVE.text]


def test_failed_save_keeps_previous_version(session: Session) -> None:
    document_id = save_document(
        session, leave_policy_metadata(), [ANNUAL_LEAVE], vectors_for([ANNUAL_LEAVE])
    )
    sections = [SICK_LEAVE, PARENTAL_LEAVE]
    wrong_size_vector = [0.1] * 768
    embeddings = [vectors_for([SICK_LEAVE])[0], wrong_size_vector]
    later_metadata = leave_policy_metadata(effective_date=date(2026, 3, 1))

    with pytest.raises(DataError):
        save_document(session, later_metadata, sections, embeddings)

    session.expire_all()
    assert session.get_one(Document, document_id).effective_date == date(2026, 1, 1)
    assert chunk_texts_of(session, document_id) == [ANNUAL_LEAVE.text]


def test_empty_sections_are_rejected_before_any_sql(session: Session) -> None:
    with pytest.raises(ValueError, match="at least one section"):
        save_document(session, leave_policy_metadata(), [], [])

    assert not session.in_transaction()


def test_mismatched_lengths_are_rejected_before_any_sql(session: Session) -> None:
    sections = [ANNUAL_LEAVE, SICK_LEAVE]

    with pytest.raises(ValueError, match="2 sections but 1 embeddings") as error:
        save_document(session, leave_policy_metadata(), sections, vectors_for([ANNUAL_LEAVE]))

    assert ANNUAL_LEAVE.text not in str(error.value)
    assert not session.in_transaction()


def test_session_with_open_transaction_is_rejected(session: Session) -> None:
    session.begin()

    with pytest.raises(InvalidRequestError):
        save_document(session, leave_policy_metadata(), [ANNUAL_LEAVE], vectors_for([ANNUAL_LEAVE]))


def test_log_line_has_ids_and_counts_but_no_text(session: Session) -> None:
    sections = [ANNUAL_LEAVE, SICK_LEAVE]

    with capture_logs() as entries:
        document_id = save_document(
            session, leave_policy_metadata(), sections, vectors_for(sections)
        )

    assert entries == [
        {
            "event": "document saved",
            "log_level": "info",
            "document_id": document_id,
            "policy_name": "Leave policy",
            "version": "v1",
            "chunk_count": 2,
        }
    ]
    assert ANNUAL_LEAVE.text not in str(entries)


def test_concurrent_save_of_same_version_waits_and_wins(engine: Engine) -> None:
    metadata = leave_policy_metadata(policy_name="Concurrency policy")
    with Session(engine) as first_session:
        document_id = save_document(
            first_session, metadata, [ANNUAL_LEAVE], vectors_for([ANNUAL_LEAVE])
        )
        first_ingested_at = first_session.get_one(Document, document_id).ingested_at
    try:
        with Session(engine) as worker_mid_save, ThreadPoolExecutor(max_workers=1) as executor:
            # Stands in for another worker's save, which holds the upsert's lock on this row.
            lock_document_row = select(Document).where(Document.id == document_id).with_for_update()
            worker_mid_save.execute(lock_document_row)
            second_save = executor.submit(save_in_another_worker, engine, metadata, [SICK_LEAVE])
            wait_until_a_session_waits_on_a_lock(engine)
            assert not second_save.done()
            worker_mid_save.commit()
            second_save.result(timeout=LOCK_WAIT_TIMEOUT_SECONDS)

        with Session(engine) as check_session:
            document = check_session.get_one(Document, document_id)
            assert document.ingested_at > first_ingested_at
            assert chunk_texts_of(check_session, document_id) == [SICK_LEAVE.text]
            rows_of_this_version = select(func.count()).where(
                Document.policy_name == metadata.policy_name, Document.version == metadata.version
            )
            assert check_session.scalar(rows_of_this_version) == 1
    finally:
        with Session(engine) as cleanup_session, cleanup_session.begin():
            cleanup_session.execute(delete(Document).where(Document.id == document_id))


def save_in_another_worker(
    engine: Engine, metadata: DocumentMetadata, sections: Sequence[SectionToStore]
) -> None:
    with Session(engine) as session:
        save_document(session, metadata, sections, vectors_for(sections, value=0.2))


def wait_until_a_session_waits_on_a_lock(engine: Engine) -> None:
    deadline = time.monotonic() + LOCK_WAIT_TIMEOUT_SECONDS
    while sessions_waiting_on_a_lock(engine) == 0:
        if time.monotonic() > deadline:
            pytest.fail("the second save never waited on the document row's lock")
        time.sleep(0.05)


def sessions_waiting_on_a_lock(engine: Engine) -> int:
    # A new connection each time: pg_stat_activity is a snapshot fixed for a transaction.
    with engine.connect() as connection:
        return connection.scalars(COUNT_SESSIONS_WAITING_ON_A_LOCK).one()
