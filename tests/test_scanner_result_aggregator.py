import json
from pathlib import Path
from typing import Any

import pytest

from services.scanner_result_aggregator import (
    ScannerReportError,
    aggregate_findings,
    parse_codeql,
    parse_semgrep,
    parse_trivy,
    should_call_llm,
)
import services.scanner_result_aggregator as aggregator_module


def _write_report(tmp_path: Path, name: str, report: Any) -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(report), encoding="utf-8")
    return path


def test_parse_semgrep_json_result(tmp_path: Path) -> None:
    report_path = _write_report(
        tmp_path,
        "semgrep.json",
        {
            "results": [
                {
                    "check_id": "python.lang.security.audit.eval-detected",
                    "path": "src/app.py",
                    "start": {"line": 12},
                    "extra": {
                        "message": "Avoid evaluating untrusted input.",
                        "severity": "ERROR",
                        "metadata": {
                            "shortDescription": "Dynamic evaluation",
                        },
                    },
                }
            ],
            "errors": [],
        },
    )

    [finding] = parse_semgrep(report_path)

    assert finding.scanner == "semgrep"
    assert finding.rule_id == "python.lang.security.audit.eval-detected"
    assert finding.title == "Dynamic evaluation"
    assert finding.description == "Avoid evaluating untrusted input."
    assert finding.severity == "high"
    assert finding.file == "src/app.py"
    assert finding.line == 12
    assert len(finding.fingerprint) == 64


def test_parse_semgrep_sarif_and_file_uri(tmp_path: Path) -> None:
    report_path = _write_report(
        tmp_path,
        "semgrep.sarif",
        {
            "runs": [
                {
                    "tool": {
                        "driver": {
                            "rules": [
                                {
                                    "id": "rule-1",
                                    "shortDescription": {"text": "Rule title"},
                                    "properties": {"security-severity": "8.2"},
                                }
                            ]
                        }
                    },
                    "results": [
                        {
                            "ruleId": "rule-1",
                            "message": {"text": "A useful finding."},
                            "locations": [
                                {
                                    "physicalLocation": {
                                        "artifactLocation": {
                                            "uri": "file:///workspace/src/app.py"
                                        },
                                        "region": {"startLine": 20},
                                    }
                                }
                            ],
                        }
                    ],
                }
            ]
        },
    )

    [finding] = parse_semgrep(report_path)

    assert finding.scanner == "semgrep"
    assert finding.title == "Rule title"
    assert finding.description == "A useful finding."
    assert finding.severity == "high"
    assert finding.file == "/workspace/src/app.py"
    assert finding.line == 20


def test_parse_trivy_sarif_output(tmp_path: Path) -> None:
    report_path = _write_report(
        tmp_path,
        "trivy.sarif",
        {
            "runs": [
                {
                    "tool": {"driver": {"rules": []}},
                    "results": [
                        {
                            "ruleId": "CVE-2026-12345",
                            "level": "error",
                            "message": {
                                "markdown": "A vulnerable dependency."
                            },
                            "locations": [
                                {
                                    "physicalLocation": {
                                        "artifactLocation": {
                                            "uri": "requirements.txt"
                                        }
                                    }
                                }
                            ],
                        }
                    ],
                }
            ]
        },
    )

    [finding] = parse_trivy(report_path)

    assert finding.scanner == "trivy"
    assert finding.rule_id == "CVE-2026-12345"
    assert finding.description == "A vulnerable dependency."
    assert finding.severity == "high"
    assert finding.file == "requirements.txt"


def test_semgrep_errors_fail_closed(tmp_path: Path) -> None:
    report_path = _write_report(
        tmp_path,
        "semgrep.json",
        {"results": [], "errors": [{"message": "Rule failed to load"}]},
    )

    with pytest.raises(ScannerReportError, match="scan errors"):
        parse_semgrep(report_path)


def test_parse_trivy_vulnerabilities_misconfig_secrets_and_licenses(
    tmp_path: Path,
) -> None:
    report_path = _write_report(
        tmp_path,
        "trivy.json",
        {
            "Results": [
                {
                    "Target": "requirements.txt",
                    "Vulnerabilities": [
                        {
                            "VulnerabilityID": "CVE-2026-12345",
                            "PkgName": "sample",
                            "PkgPath": "site-packages/sample",
                            "Title": "Sample vulnerability",
                            "Description": "A vulnerable dependency.",
                            "Severity": "CRITICAL",
                        }
                    ],
                    "Misconfigurations": [
                        {
                            "ID": "AVD-EXAMPLE-001",
                            "Title": "Container runs as root",
                            "Message": "Configure a non-root user.",
                            "Severity": "HIGH",
                            "Target": "Dockerfile",
                            "CauseMetadata": {"StartLine": 4},
                        }
                    ],
                    "Secrets": [
                        {
                            "RuleID": "generic-api-key",
                            "Title": "Generic API Key",
                            "Severity": "HIGH",
                            "Target": "src/config.py",
                            "StartLine": 18,
                            "Match": "must-never-be-in-the-report",
                        }
                    ],
                    "Licenses": [
                        {
                            "Name": "AGPL-3.0",
                            "Category": "restricted",
                            "Severity": "MEDIUM",
                            "PkgName": "sample",
                            "PkgPath": "site-packages/sample",
                        }
                    ],
                }
            ]
        },
    )

    findings = parse_trivy(report_path)

    assert [finding.rule_id for finding in findings] == [
        "CVE-2026-12345",
        "AVD-EXAMPLE-001",
        "generic-api-key",
        "AGPL-3.0",
    ]
    assert [finding.severity for finding in findings] == [
        "critical",
        "high",
        "high",
        "medium",
    ]
    assert findings[0].cve == "CVE-2026-12345"
    assert findings[1].line == 4
    assert findings[2].file == "src/config.py"
    assert "must-never-be-in-the-report" not in findings[2].model_dump_json()


def test_empty_trivy_results_are_clean(tmp_path: Path) -> None:
    report_path = _write_report(tmp_path, "trivy.json", {"Results": None})

    assert parse_trivy(report_path) == []


def test_trivy_report_without_results_is_clean_when_metadata_is_valid(
    tmp_path: Path,
) -> None:
    report_path = _write_report(
        tmp_path,
        "trivy.json",
        {
            "SchemaVersion": 2,
            "Trivy": {"Version": "0.76.0"},
            "ArtifactName": "source",
            "ArtifactType": "filesystem",
        },
    )

    assert parse_trivy(report_path) == []


def test_trivy_report_without_results_is_invalid(tmp_path: Path) -> None:
    report_path = _write_report(tmp_path, "trivy.json", {})

    with pytest.raises(ScannerReportError, match="no Results"):
        parse_trivy(report_path)


def test_sarif_unsuccessful_invocation_fails_closed(
    tmp_path: Path,
) -> None:
    report_path = _write_report(
        tmp_path,
        "codeql.sarif",
        {
            "runs": [
                {
                    "tool": {"driver": {"rules": []}},
                    "invocations": [{"executionSuccessful": False}],
                    "results": [],
                }
            ]
        },
    )

    with pytest.raises(ScannerReportError, match="unsuccessful scan"):
        parse_codeql(report_path)


def test_parse_codeql_sarif_with_rule_severity_and_location(
    tmp_path: Path,
) -> None:
    report_path = _write_report(
        tmp_path,
        "codeql.sarif",
        {
            "version": "2.1.0",
            "runs": [
                {
                    "tool": {
                        "driver": {
                            "rules": [
                                {
                                    "id": "py/sql-injection",
                                    "shortDescription": {
                                        "text": "SQL injection"
                                    },
                                    "defaultConfiguration": {
                                        "level": "warning"
                                    },
                                    "properties": {
                                        "security-severity": "9.5"
                                    },
                                }
                            ]
                        }
                    },
                    "results": [
                        {
                            "ruleId": "py/sql-injection",
                            "level": "warning",
                            "message": {
                                "text": "User input reaches a SQL query."
                            },
                            "locations": [
                                {
                                    "physicalLocation": {
                                        "artifactLocation": {
                                            "uri": "src/db.py"
                                        },
                                        "region": {"startLine": 42},
                                    }
                                }
                            ],
                        }
                    ],
                }
            ],
        },
    )

    [finding] = parse_codeql(report_path)

    assert finding.scanner == "codeql"
    assert finding.rule_id == "py/sql-injection"
    assert finding.title == "SQL injection"
    assert finding.description == "User input reaches a SQL query."
    assert finding.severity == "critical"
    assert finding.file == "src/db.py"
    assert finding.line == 42


@pytest.mark.parametrize(
    ("parser", "name"),
    [
        (parse_semgrep, "semgrep.json"),
        (parse_trivy, "trivy.json"),
        (parse_codeql, "codeql.sarif"),
    ],
)
def test_missing_report_fails_closed(
    tmp_path: Path,
    parser: Any,
    name: str,
) -> None:
    with pytest.raises(ScannerReportError, match="Cannot read"):
        parser(tmp_path / name)


def test_oversized_report_fails_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    report_path = tmp_path / "semgrep.json"
    report_path.write_text('{"results": []}', encoding="utf-8")
    monkeypatch.setattr(aggregator_module, "MAX_REPORT_BYTES", 1)

    with pytest.raises(ScannerReportError, match="size limit"):
        parse_semgrep(report_path)


def test_aggregate_findings_requires_every_report(
    tmp_path: Path,
) -> None:
    semgrep = _write_report(
        tmp_path,
        "semgrep.json",
        {"results": [], "errors": []},
    )
    trivy = _write_report(tmp_path, "trivy.json", {"Results": []})

    with pytest.raises(ScannerReportError, match="Cannot read"):
        aggregate_findings(
            semgrep,
            trivy,
            tmp_path / "missing-codeql.sarif",
        )


def test_should_call_llm_only_when_scanners_find_nothing(
    tmp_path: Path,
) -> None:
    clean_semgrep = _write_report(
        tmp_path, "semgrep.json", {"results": [], "errors": []}
    )
    clean_trivy = _write_report(tmp_path, "trivy.json", {"Results": []})
    clean_codeql = _write_report(
        tmp_path,
        "codeql.sarif",
        {
            "runs": [
                {"tool": {"driver": {"rules": []}}, "results": []}
            ]
        },
    )

    findings = aggregate_findings(
        clean_semgrep,
        clean_trivy,
        clean_codeql,
    )

    assert findings == []
    assert should_call_llm(findings) is True
