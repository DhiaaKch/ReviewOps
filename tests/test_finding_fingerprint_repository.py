import asyncio

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from database import Base
from models.finding_fingerprint_db import FindingFingerprintDB
from repositories.finding_fingerprint_repository import (
    FindingFingerprintRepository,
)


def test_finding_fingerprint_repository_enforces_uniqueness() -> None:
    async def run_test() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            session_factory = async_sessionmaker(
                engine,
                expire_on_commit=False,
            )
            repository = FindingFingerprintRepository()

            async with session_factory() as session:
                assert await repository.save_if_new(
                    session,
                    "owner/repo",
                    1,
                    "a" * 64,
                )
                assert await repository.exists(
                    session,
                    "owner/repo",
                    1,
                    "a" * 64,
                )
                assert not await repository.save_if_new(
                    session,
                    "owner/repo",
                    1,
                    "a" * 64,
                )

                assert await repository.save_if_new(
                    session,
                    "owner/repo",
                    2,
                    "a" * 64,
                )
                assert await repository.save_if_new(
                    session,
                    "owner/repo",
                    1,
                    "b" * 64,
                )

                records = (
                    await session.scalars(
                        Base.metadata.tables[
                            FindingFingerprintDB.__tablename__
                        ].select()
                    )
                ).all()
                assert len(records) == 3

            async with session_factory() as session:
                session.add_all(
                    [
                        FindingFingerprintDB(
                            repository="owner/repo",
                            pr_number=1,
                            fingerprint="c" * 64,
                        ),
                        FindingFingerprintDB(
                            repository="owner/repo",
                            pr_number=1,
                            fingerprint="c" * 64,
                        ),
                    ]
                )
                with pytest.raises(IntegrityError):
                    await session.commit()
                await session.rollback()
        finally:
            await engine.dispose()

    asyncio.run(run_test())


def test_finding_fingerprint_publication_states_and_recovery_candidates(
) -> None:
    async def run_test() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            session_factory = async_sessionmaker(
                engine,
                expire_on_commit=False,
            )
            repository = FindingFingerprintRepository()

            async with session_factory() as session:
                for fingerprint in ("pending", "failed", "published", "publishing"):
                    assert await repository.save_if_new(
                        session,
                        "owner/repo",
                        1,
                        fingerprint.ljust(64, "0"),
                    )

                await repository.mark_failed_many(
                    session,
                    "owner/repo",
                    1,
                    ["failed".ljust(64, "0")],
                )
                await repository.mark_publishing_many(
                    session,
                    "owner/repo",
                    1,
                    ["publishing".ljust(64, "0")],
                )
                await repository.mark_published_many(
                    session,
                    "owner/repo",
                    1,
                    ["published".ljust(64, "0")],
                    github_comment_id="comment-123",
                )
                published = await session.scalar(
                    select(FindingFingerprintDB).where(
                        FindingFingerprintDB.fingerprint
                        == "published".ljust(64, "0")
                    )
                )
                assert published is not None
                assert published.status == "published"
                assert published.github_comment_id == "comment-123"

                candidates = await repository.find_recovery_candidates(
                    session,
                    limit=10,
                )
                assert {candidate.status for candidate in candidates} == {
                    "pending",
                    "failed",
                }
                assert len(
                    await repository.find_recovery_candidates(
                        session,
                        limit=1,
                    )
                ) == 1
                assert await repository.find_recovery_candidates(
                    session,
                    limit=0,
                ) == []

            async with session_factory() as session:
                for status in ("pending", "failed"):
                    candidate = (
                        await session.scalars(
                            select(FindingFingerprintDB).where(
                                FindingFingerprintDB.status == status
                            )
                        )
                    ).first()
                    assert candidate is not None
                    record = await session.get(
                        FindingFingerprintDB,
                        candidate.id,
                    )
                    assert record is not None
                    record.status = "published"
                await session.commit()

                assert await repository.find_recovery_candidates(
                    session,
                    limit=10,
                ) == []
        finally:
            await engine.dispose()

    asyncio.run(run_test())


def test_claim_for_publication_retries_failed_but_not_published_findings(
) -> None:
    async def run_test() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            session_factory = async_sessionmaker(
                engine,
                expire_on_commit=False,
            )
            repository = FindingFingerprintRepository()
            fingerprint = "d" * 64

            async with session_factory() as session:
                assert await repository.claim_for_publication(
                    session,
                    "owner/repo",
                    1,
                    fingerprint,
                )
                assert not await repository.claim_for_publication(
                    session,
                    "owner/repo",
                    1,
                    fingerprint,
                )
                await repository.mark_failed(
                    session,
                    "owner/repo",
                    1,
                    fingerprint,
                )
                assert await repository.claim_for_publication(
                    session,
                    "owner/repo",
                    1,
                    fingerprint,
                )
                await repository.mark_published(
                    session,
                    "owner/repo",
                    1,
                    fingerprint,
                    github_comment_id=None,
                )
                assert not await repository.claim_for_publication(
                    session,
                    "owner/repo",
                    1,
                    fingerprint,
                )
        finally:
            await engine.dispose()

    asyncio.run(run_test())
