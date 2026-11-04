import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import Any

from services.recovery_metrics import RecoveryMetrics


logger = logging.getLogger(__name__)


class RecoveryScheduler:
    def __init__(
        self,
        recovery_worker: Any,
        interval_seconds: int = 60,
        batch_limit: int = 100,
        metrics: RecoveryMetrics | None = None,
    ) -> None:
        if interval_seconds <= 0:
            raise ValueError("interval_seconds must be positive")
        if batch_limit <= 0:
            raise ValueError("batch_limit must be positive")
        self.recovery_worker = recovery_worker
        self.interval_seconds = interval_seconds
        self.batch_limit = batch_limit
        self.metrics = metrics or RecoveryMetrics()
        self._is_running = False
        self.last_cycle_at: datetime | None = None

    @property
    def is_running(self) -> bool:
        return self._is_running

    async def run_once(self) -> None:
        started_at = time.perf_counter()
        logger.info("Starting recovery discovery cycle")
        cycle_failed = False
        scanned_before = self.metrics.candidates_scanned
        recovered_before = self.metrics.recovered_count
        failed_before = self.metrics.failed_count
        unknown_before = self.metrics.unknown_count
        try:
            candidates = (
                await self.recovery_worker.find_recovery_candidates(
                    limit=self.batch_limit,
                )
            )
            for _candidate in candidates:
                self.metrics.record_candidate()
        except Exception:
            cycle_failed = True
            self.metrics.record_failure()
            logger.exception("Recovery discovery cycle failed")
            raise
        finally:
            duration = time.perf_counter() - started_at
            self.metrics.record_cycle_duration(duration)
            self.last_cycle_at = datetime.now(timezone.utc)
            snapshot = self.metrics.snapshot()
            logger.info(
                "Recovery cycle %s: scanned=%d recovered=%d failed=%d "
                "unknown=%d duration=%.2fs",
                "failed" if cycle_failed else "completed",
                snapshot["candidates_scanned"] - scanned_before,
                snapshot["recovered_count"] - recovered_before,
                snapshot["failed_count"] - failed_before,
                snapshot["unknown_count"] - unknown_before,
                snapshot["cycle_duration_seconds"],
            )

    async def run_forever(self) -> None:
        self._is_running = True
        try:
            while True:
                try:
                    await self.run_once()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("Recovery scheduler cycle raised an error")
                await asyncio.sleep(self.interval_seconds)
        finally:
            self._is_running = False
