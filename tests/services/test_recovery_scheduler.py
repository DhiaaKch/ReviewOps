import asyncio
import logging
from unittest.mock import AsyncMock, Mock

import pytest

from services.recovery_metrics import RecoveryMetrics
from services.recovery_scheduler import RecoveryScheduler


def test_run_once_scans_a_bounded_batch_and_updates_metrics() -> None:
    async def run_test() -> None:
        worker = Mock()
        worker.find_recovery_candidates = AsyncMock(
            return_value=[object(), object()]
        )
        metrics = RecoveryMetrics()
        scheduler = RecoveryScheduler(
            worker,
            batch_limit=2,
            metrics=metrics,
        )

        await scheduler.run_once()

        worker.find_recovery_candidates.assert_awaited_once_with(limit=2)
        assert metrics.snapshot()["candidates_scanned"] == 2

    asyncio.run(run_test())


def test_empty_cycle_records_zero_candidates() -> None:
    async def run_test() -> None:
        worker = Mock()
        worker.find_recovery_candidates = AsyncMock(return_value=[])
        metrics = RecoveryMetrics()
        scheduler = RecoveryScheduler(worker, metrics=metrics)

        await scheduler.run_once()

        assert metrics.snapshot()["candidates_scanned"] == 0
        assert metrics.snapshot()["recovered_count"] == 0
        assert metrics.snapshot()["failed_count"] == 0
        assert metrics.snapshot()["unknown_count"] == 0

    asyncio.run(run_test())


def test_run_once_records_duration_when_discovery_fails(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def run_test() -> None:
        worker = Mock()
        worker.find_recovery_candidates = AsyncMock(
            side_effect=RuntimeError("database unavailable")
        )
        metrics = RecoveryMetrics()
        scheduler = RecoveryScheduler(worker, metrics=metrics)

        with pytest.raises(RuntimeError, match="database unavailable"):
            await scheduler.run_once()

        snapshot = metrics.snapshot()
        assert snapshot["failed_count"] == 1
        assert snapshot["cycle_duration_seconds"] >= 0

    with caplog.at_level(logging.ERROR):
        asyncio.run(run_test())
    assert "Recovery discovery cycle failed" in caplog.text


def test_run_forever_repeats_after_interval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run_test() -> None:
        worker = Mock()
        worker.find_recovery_candidates = AsyncMock(return_value=[])
        scheduler = RecoveryScheduler(worker, interval_seconds=7)
        scheduler.run_once = AsyncMock()
        sleep = AsyncMock(side_effect=[None, asyncio.CancelledError()])
        monkeypatch.setattr(
            "services.recovery_scheduler.asyncio.sleep",
            sleep,
        )

        with pytest.raises(asyncio.CancelledError):
            await scheduler.run_forever()

        assert scheduler.run_once.await_count == 2
        assert sleep.await_count == 2
        sleep.assert_awaited_with(7)

    asyncio.run(run_test())


def test_run_forever_logs_cycle_error_and_continues(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def run_test() -> None:
        worker = Mock()
        worker.find_recovery_candidates = AsyncMock(return_value=[])
        scheduler = RecoveryScheduler(worker)
        scheduler.run_once = AsyncMock(
            side_effect=[RuntimeError("temporary"), None]
        )
        sleep = AsyncMock(side_effect=[None, asyncio.CancelledError()])
        monkeypatch.setattr(
            "services.recovery_scheduler.asyncio.sleep",
            sleep,
        )

        with pytest.raises(asyncio.CancelledError):
            await scheduler.run_forever()

        assert scheduler.run_once.await_count == 2

    with caplog.at_level(logging.ERROR):
        asyncio.run(run_test())
    assert "Recovery scheduler cycle raised an error" in caplog.text
