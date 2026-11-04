import asyncio

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import services.recovery_worker as recovery_worker_module
from database import Base
from repositories.finding_fingerprint_repository import (
    FindingFingerprintRepository,
)
from services.recovery_worker import RecoveryWorker


def test_recovery_worker_returns_pending_and_failed_records_with_limit(
    monkeypatch,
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
            monkeypatch.setattr(
                recovery_worker_module,
                "SessionLocal",
                session_factory,
            )
            repository = FindingFingerprintRepository()
            worker = RecoveryWorker(repository)
            assert await worker.find_recovery_candidates() == []

            async with session_factory() as session:
                for index, status in enumerate(
                    ("pending", "failed", "published", "publishing")
                ):
                    fingerprint = str(index).zfill(64)
                    assert await repository.save_if_new(
                        session,
                        "owner/repo",
                        1,
                        fingerprint,
                    )
                    if status == "failed":
                        await repository.mark_failed(
                            session,
                            "owner/repo",
                            1,
                            fingerprint,
                        )
                    elif status == "published":
                        await repository.mark_published(
                            session,
                            "owner/repo",
                            1,
                            fingerprint,
                            github_comment_id="comment-1",
                        )
                    elif status == "publishing":
                        await repository.mark_publishing(
                            session,
                            "owner/repo",
                            1,
                            fingerprint,
                        )

            candidates = await worker.find_recovery_candidates()
            assert {candidate.status for candidate in candidates} == {
                "pending",
                "failed",
            }

            limited = await worker.find_recovery_candidates(limit=1)
            assert len(limited) == 1
            assert limited[0].status in {"pending", "failed"}

            async with session_factory() as session:
                for fingerprint in (
                    str(0).zfill(64),
                    str(1).zfill(64),
                ):
                    await repository.mark_published(
                        session,
                        "owner/repo",
                        1,
                        fingerprint,
                        github_comment_id=None,
                    )

            assert await worker.find_recovery_candidates() == []
        finally:
            await engine.dispose()

    asyncio.run(run_test())
