from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class RecoveryHealthMetrics(BaseModel):
    candidates_scanned: int
    recovered_count: int
    failed_count: int
    unknown_count: int
    cycle_duration_seconds: float


class RecoveryHealthResponse(BaseModel):
    status: Literal["healthy", "degraded", "unavailable"]
    scheduler_running: bool
    metrics: RecoveryHealthMetrics
    dead_letter_count: int | None
    last_cycle_at: datetime | None
