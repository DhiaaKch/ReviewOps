from models.review_finding import ReviewFinding
from services.finding_fingerprint import finding_fingerprint


def _finding(**overrides: object) -> ReviewFinding:
    values: dict[str, object] = {
        "file": "src/auth.py",
        "line": 42,
        "severity": "high",
        "title": "Missing authorization check",
        "description": "This endpoint may allow unauthorized access.",
        "recommendation": "Require authorization before continuing.",
    }
    values.update(overrides)
    return ReviewFinding.model_validate(values)


def test_identical_findings_have_identical_fingerprints() -> None:
    first = _finding()
    second = _finding()

    assert finding_fingerprint(first) == finding_fingerprint(second)


def test_surrounding_whitespace_does_not_change_fingerprint() -> None:
    baseline = _finding()
    whitespace_variant = _finding(
        file="  src/auth.py ",
        title=" Missing authorization check  ",
        description=" This endpoint may allow unauthorized access.\n",
    )

    assert finding_fingerprint(baseline) == finding_fingerprint(
        whitespace_variant
    )


def test_changing_file_changes_fingerprint() -> None:
    assert finding_fingerprint(_finding()) != finding_fingerprint(
        _finding(file="src/session.py")
    )


def test_changing_title_changes_fingerprint() -> None:
    assert finding_fingerprint(_finding()) != finding_fingerprint(
        _finding(title="Missing authentication check")
    )


def test_changing_description_changes_fingerprint() -> None:
    assert finding_fingerprint(_finding()) != finding_fingerprint(
        _finding(description="A different issue description.")
    )


def test_changing_only_line_number_does_not_change_fingerprint() -> None:
    assert finding_fingerprint(_finding(line=42)) == finding_fingerprint(
        _finding(line=87)
    )
