import asyncio
import importlib
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import Response
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.exc import SQLAlchemyError

from database import Base
from models.finding_fingerprint_db import FindingFingerprintDB
from services.recovery_metrics import RecoveryMetrics


def _main_module(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    return importlib.import_module("main")


def _scheduler(running: bool = True) -> SimpleNamespace:
    metrics = RecoveryMetrics()
    metrics.record_candidate()
    metrics.record_recovered()
    metrics.record_failure()
    metrics.record_unknown()
    metrics.record_cycle_duration(1.5)
    return SimpleNamespace(
        is_running=running,
        metrics=metrics,
        last_cycle_at=datetime(2026, 10, 14, tzinfo=timezone.utc),
    )


def test_recovery_health_returns_healthy_status_and_shared_metrics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run_test() -> None:
        main_module = _main_module(monkeypatch)
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            session_factory = async_sessionmaker(
                engine,
                expire_on_commit=False,
            )
            monkeypatch.setattr(main_module, "SessionLocal", session_factory)
            scheduler = _scheduler()
            monkeypatch.setattr(main_module, "recovery_scheduler", scheduler)

            response = Response()
            result = await main_module.recovery_health_check(response)

            assert result.status == "healthy"
            assert result.scheduler_running
            assert result.dead_letter_count == 0
            assert result.last_cycle_at == scheduler.last_cycle_at
            assert result.metrics.model_dump() == scheduler.metrics.snapshot()
            assert response.status_code == 200
        finally:
            await engine.dispose()

    asyncio.run(run_test())


@pytest.mark.parametrize(
    ("scheduler_running", "dead_letter_count", "expected_status"),
    [
        (False, 0, "degraded"),
        (True, 1, "degraded"),
    ],
)
def test_recovery_health_reports_degraded_conditions(
    monkeypatch: pytest.MonkeyPatch,
    scheduler_running: bool,
    dead_letter_count: int,
    expected_status: str,
) -> None:
    async def run_test() -> None:
        main_module = _main_module(monkeypatch)
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            session_factory = async_sessionmaker(
                engine,
                expire_on_commit=False,
            )
            if dead_letter_count:
                async with session_factory() as session:
                    session.add(
                        FindingFingerprintDB(
                            repository="owner/repo",
                            pr_number=10,
                            fingerprint="a" * 64,
                            status="dead_letter",
                        )
                    )
                    await session.commit()

            monkeypatch.setattr(main_module, "SessionLocal", session_factory)
            monkeypatch.setattr(
                main_module,
                "recovery_scheduler",
                _scheduler(running=scheduler_running),
            )

            result = await main_module.recovery_health_check(Response())

            assert result.status == expected_status
            assert result.dead_letter_count == dead_letter_count
        finally:
            await engine.dispose()

    asyncio.run(run_test())


def test_recovery_health_reports_unavailable_on_database_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run_test() -> None:
        main_module = _main_module(monkeypatch)
        scheduler = _scheduler()
        monkeypatch.setattr(main_module, "recovery_scheduler", scheduler)

        @asynccontextmanager
        async def failing_session():
            raise SQLAlchemyError("database unavailable")
            yield

        monkeypatch.setattr(
            main_module,
            "SessionLocal",
            failing_session,
        )
        response = Response()

        result = await main_module.recovery_health_check(response)

        assert result.status == "unavailable"
        assert result.dead_letter_count is None
        assert result.scheduler_running
        assert result.metrics.model_dump() == scheduler.metrics.snapshot()
        assert response.status_code == 503

    asyncio.run(run_test())
