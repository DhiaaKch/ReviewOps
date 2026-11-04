from services.recovery_metrics import RecoveryMetrics


def test_recovery_metrics_record_counts_duration_and_snapshot() -> None:
    metrics = RecoveryMetrics()

    metrics.record_candidate()
    metrics.record_candidate()
    metrics.record_recovered()
    metrics.record_failure()
    metrics.record_unknown()
    metrics.record_cycle_duration(1.25)

    assert metrics.snapshot() == {
        "candidates_scanned": 2,
        "recovered_count": 1,
        "failed_count": 1,
        "unknown_count": 1,
        "cycle_duration_seconds": 1.25,
    }


def test_recovery_metrics_reject_negative_duration() -> None:
    metrics = RecoveryMetrics()

    try:
        metrics.record_cycle_duration(-0.1)
    except ValueError as exc:
        assert str(exc) == "cycle duration must be non-negative"
    else:
        raise AssertionError("Negative duration should not be accepted")
