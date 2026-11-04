class RecoveryMetrics:
    def __init__(self) -> None:
        self.candidates_scanned: int = 0
        self.recovered_count: int = 0
        self.failed_count: int = 0
        self.unknown_count: int = 0
        self.cycle_duration_seconds: float = 0.0

    def record_candidate(self) -> None:
        self.candidates_scanned += 1

    def record_recovered(self) -> None:
        self.recovered_count += 1

    def record_failure(self) -> None:
        self.failed_count += 1

    def record_unknown(self) -> None:
        self.unknown_count += 1

    def record_cycle_duration(self, seconds: float) -> None:
        if seconds < 0:
            raise ValueError("cycle duration must be non-negative")
        self.cycle_duration_seconds = seconds

    def snapshot(self) -> dict[str, int | float]:
        return {
            "candidates_scanned": self.candidates_scanned,
            "recovered_count": self.recovered_count,
            "failed_count": self.failed_count,
            "unknown_count": self.unknown_count,
            "cycle_duration_seconds": self.cycle_duration_seconds,
        }
