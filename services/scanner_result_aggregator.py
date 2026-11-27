import hashlib
import json
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from models.scanner_finding import ScannerFinding


MAX_REPORT_BYTES = 100 * 1024 * 1024


class ScannerReportError(Exception):
    """Raised when a scanner report is missing or invalid."""


def _fingerprint(
    scanner: str,
    rule_id: str,
    file: str | None,
    line: int | None,
    title: str,
) -> str:
    identity = json.dumps(
        {
            "scanner": scanner,
            "rule_id": rule_id,
            "file": file,
            "line": line,
            "title": title,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _read_json(path: str | Path) -> dict[str, Any]:
    try:
        report_path = Path(path)
        if report_path.stat().st_size > MAX_REPORT_BYTES:
            raise ScannerReportError(
                f"Scanner report exceeds the size limit: {path}"
            )
        with report_path.open("r", encoding="utf-8") as report_file:
            report = json.load(report_file)
    except ScannerReportError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ScannerReportError(
            f"Cannot read scanner report: {path}"
        ) from exc

    if not isinstance(report, dict):
        raise ScannerReportError(f"Invalid report structure: {path}")
    return report


def _require_mapping(value: Any, context: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ScannerReportError(f"Invalid {context} structure")
    return value


def _optional_line(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return None


def _optional_text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _artifact_path(value: Any) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    parsed = urlsplit(value)
    if parsed.scheme == "file":
        path = unquote(parsed.path)
        if parsed.netloc:
            path = f"//{parsed.netloc}{path}"
        if len(path) > 2 and path[0] == "/" and path[2] == ":":
            path = path[1:]
    else:
        path = unquote(value)
    normalized = path.replace("\\", "/")
    for prefix in ("/workspace/source/", "workspace/source/", "source/"):
        if normalized.startswith(prefix):
            return normalized[len(prefix):]
    return normalized


def _severity(value: Any) -> str:
    normalized = str(value or "unknown").strip().lower()
    mapping = {
        "critical": "critical",
        "high": "high",
        "error": "high",
        "medium": "medium",
        "moderate": "medium",
        "warning": "medium",
        "low": "low",
        "info": "low",
        "note": "low",
    }
    return mapping.get(normalized, "unknown")


def _sarif_severity(result: dict[str, Any], rule: dict[str, Any]) -> str:
    for source in (result, rule):
        properties = source.get("properties")
        if isinstance(properties, dict):
            score = properties.get("security-severity")
            try:
                numeric_score = float(score)
            except (TypeError, ValueError):
                pass
            else:
                if numeric_score >= 9.0:
                    return "critical"
                if numeric_score >= 7.0:
                    return "high"
                if numeric_score >= 4.0:
                    return "medium"
                return "low"

    configuration = rule.get("defaultConfiguration")
    configured_level = (
        configuration.get("level")
        if isinstance(configuration, dict)
        else None
    )
    return _severity(
        result.get("level")
        or configured_level
        or rule.get("level")
    )


def _sarif_rule_index(run: dict[str, Any]) -> dict[str, dict[str, Any]]:
    tool = _require_mapping(run.get("tool"), "SARIF tool")
    driver = _require_mapping(tool.get("driver"), "SARIF driver")
    rules = driver.get("rules", [])
    if not isinstance(rules, list):
        raise ScannerReportError("Invalid SARIF rules structure")

    index: dict[str, dict[str, Any]] = {}
    for rule in rules:
        rule_data = _require_mapping(rule, "SARIF rule")
        rule_id = _optional_text(rule_data.get("id"))
        if rule_id:
            index[rule_id] = rule_data
    return index


def _parse_sarif(report: dict[str, Any], scanner: str) -> list[ScannerFinding]:
    runs = report.get("runs")
    if not isinstance(runs, list) or not runs:
        raise ScannerReportError(f"{scanner} SARIF report has no runs")

    findings: list[ScannerFinding] = []
    for raw_run in runs:
        run = _require_mapping(raw_run, "SARIF run")
        invocations = run.get("invocations", [])
        if not isinstance(invocations, list):
            raise ScannerReportError("Invalid SARIF invocations structure")
        for raw_invocation in invocations:
            invocation = _require_mapping(
                raw_invocation, "SARIF invocation"
            )
            if invocation.get("executionSuccessful") is False:
                raise ScannerReportError(
                    f"{scanner} reported an unsuccessful scan"
                )
            notifications = invocation.get(
                "toolExecutionNotifications", []
            )
            if not isinstance(notifications, list):
                raise ScannerReportError(
                    "Invalid SARIF execution notifications"
                )
            if any(
                isinstance(notification, dict)
                and notification.get("level") == "error"
                for notification in notifications
            ):
                raise ScannerReportError(
                    f"{scanner} reported a scan execution error"
                )

        rules = _sarif_rule_index(run)
        results = run.get("results", [])
        if not isinstance(results, list):
            raise ScannerReportError("Invalid SARIF results structure")

        for raw_result in results:
            result = _require_mapping(raw_result, "SARIF result")
            rule_id = str(result.get("ruleId") or "unknown")
            rule = rules.get(rule_id, {})
            message = result.get("message") or {}
            message = _require_mapping(message, "SARIF message")
            title = (
                _optional_text(
                    (rule.get("shortDescription") or {}).get("text")
                    if isinstance(rule.get("shortDescription"), dict)
                    else None
                )
                or _optional_text(message.get("text"))
                or _optional_text(message.get("markdown"))
                or rule_id
            )
            description = (
                _optional_text(message.get("text"))
                or _optional_text(message.get("markdown"))
                or title
            )

            locations = result.get("locations") or []
            if not isinstance(locations, list):
                raise ScannerReportError("Invalid SARIF locations structure")
            file_path: str | None = None
            line: int | None = None
            if locations:
                first_location = _require_mapping(
                    locations[0], "SARIF location"
                )
                physical = first_location.get("physicalLocation") or {}
                physical = _require_mapping(
                    physical, "SARIF physical location"
                )
                artifact = physical.get("artifactLocation") or {}
                artifact = _require_mapping(
                    artifact, "SARIF artifact location"
                )
                region = physical.get("region") or {}
                region = _require_mapping(region, "SARIF region")
                file_path = _artifact_path(artifact.get("uri"))
                line = _optional_line(region.get("startLine"))

            findings.append(
                ScannerFinding(
                    scanner=scanner,
                    rule_id=rule_id,
                    title=title,
                    description=description,
                    severity=_sarif_severity(result, rule),
                    file=file_path,
                    line=line,
                    cve=(
                        rule_id
                        if scanner == "trivy" and rule_id.startswith("CVE-")
                        else None
                    ),
                    fingerprint=_fingerprint(
                        scanner, rule_id, file_path, line, title
                    ),
                )
            )
    return findings


def parse_semgrep(path: str | Path) -> list[ScannerFinding]:
    report = _read_json(path)
    if "runs" in report:
        return _parse_sarif(report, "semgrep")

    results = report.get("results")
    errors = report.get("errors", [])
    if not isinstance(results, list) or not isinstance(errors, list):
        raise ScannerReportError("Semgrep report is incomplete")
    if errors:
        raise ScannerReportError("Semgrep reported one or more scan errors")

    findings: list[ScannerFinding] = []
    for raw_result in results:
        result = _require_mapping(raw_result, "Semgrep result")
        extra = result.get("extra") or {}
        extra = _require_mapping(extra, "Semgrep extra")
        metadata = extra.get("metadata") or {}
        metadata = _require_mapping(metadata, "Semgrep metadata")
        start = result.get("start") or {}
        start = _require_mapping(start, "Semgrep start location")

        rule_id = str(result.get("check_id") or "unknown")
        title = (
            _optional_text(metadata.get("shortDescription"))
            or _optional_text(metadata.get("name"))
            or _optional_text(extra.get("message"))
            or rule_id
        )
        description = _optional_text(extra.get("message")) or title
        file_path = _artifact_path(_optional_text(result.get("path")))
        line = _optional_line(start.get("line"))

        findings.append(
            ScannerFinding(
                scanner="semgrep",
                rule_id=rule_id,
                title=title,
                description=description,
                severity=_severity(
                    metadata.get("impact")
                    or metadata.get("severity")
                    or extra.get("severity")
                ),
                file=file_path,
                line=line,
                fingerprint=_fingerprint(
                    "semgrep", rule_id, file_path, line, title
                ),
            )
        )
    return findings


def parse_codeql(path: str | Path) -> list[ScannerFinding]:
    return _parse_sarif(_read_json(path), "codeql")


def _trivy_records(value: Any, context: str) -> list[dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ScannerReportError(f"Invalid Trivy {context} structure")
    return [_require_mapping(record, f"Trivy {context}") for record in value]


def parse_trivy(path: str | Path) -> list[ScannerFinding]:
    report = _read_json(path)
    if "runs" in report:
        return _parse_sarif(report, "trivy")

    results = report.get("Results")
    if results is None:
        if "Results" not in report:
            trivy_metadata = report.get("Trivy")
            if (
                report.get("SchemaVersion") == 2
                and _optional_text(report.get("ArtifactName"))
                and _optional_text(report.get("ArtifactType"))
                and isinstance(trivy_metadata, dict)
                and _optional_text(trivy_metadata.get("Version"))
            ):
                return []
            raise ScannerReportError("Trivy report has no Results field")
        return []
    if not isinstance(results, list):
        raise ScannerReportError("Invalid Trivy Results structure")

    findings: list[ScannerFinding] = []
    for raw_result in results:
        result = _require_mapping(raw_result, "Trivy result")
        target = _optional_text(result.get("Target")) or "unknown"

        for vulnerability in _trivy_records(
            result.get("Vulnerabilities"), "vulnerabilities"
        ):
            rule_id = (
                _optional_text(vulnerability.get("VulnerabilityID"))
                or "unknown"
            )
            package = (
                _optional_text(vulnerability.get("PkgName")) or "Package"
            )
            title = (
                _optional_text(vulnerability.get("Title"))
                or f"{package} vulnerability"
            )
            file_path = (
                _optional_text(vulnerability.get("PkgPath")) or target
            )
            file_path = _artifact_path(file_path)
            description = (
                _optional_text(vulnerability.get("Description")) or title
            )
            findings.append(
                ScannerFinding(
                    scanner="trivy",
                    rule_id=rule_id,
                    title=title,
                    description=description,
                    severity=_severity(vulnerability.get("Severity")),
                    file=file_path,
                    cve=rule_id if rule_id.startswith("CVE-") else None,
                    fingerprint=_fingerprint(
                        "trivy", rule_id, file_path, None, title
                    ),
                )
            )

        for misconfiguration in _trivy_records(
            result.get("Misconfigurations"), "misconfigurations"
        ):
            rule_id = _optional_text(misconfiguration.get("ID")) or "unknown"
            title = (
                _optional_text(misconfiguration.get("Title")) or rule_id
            )
            file_path = (
                _optional_text(misconfiguration.get("Target")) or target
            )
            file_path = _artifact_path(file_path)
            cause = misconfiguration.get("CauseMetadata")
            cause = cause if isinstance(cause, dict) else {}
            line = _optional_line(cause.get("StartLine"))
            findings.append(
                ScannerFinding(
                    scanner="trivy",
                    rule_id=rule_id,
                    title=title,
                    description=(
                        _optional_text(misconfiguration.get("Message"))
                        or title
                    ),
                    severity=_severity(misconfiguration.get("Severity")),
                    file=file_path,
                    line=line,
                    fingerprint=_fingerprint(
                        "trivy", rule_id, file_path, line, title
                    ),
                )
            )

        for secret in _trivy_records(result.get("Secrets"), "secrets"):
            rule_id = _optional_text(secret.get("RuleID")) or "unknown"
            title = (
                _optional_text(secret.get("Title"))
                or "Potential exposed secret"
            )
            file_path = _optional_text(secret.get("Target")) or target
            file_path = _artifact_path(file_path)
            line = _optional_line(secret.get("StartLine"))
            findings.append(
                ScannerFinding(
                    scanner="trivy",
                    rule_id=rule_id,
                    title=title,
                    description=title,
                    severity=_severity(secret.get("Severity")),
                    file=file_path,
                    line=line,
                    fingerprint=_fingerprint(
                        "trivy", rule_id, file_path, line, title
                    ),
                )
            )

        for license_finding in _trivy_records(
            result.get("Licenses"), "licenses"
        ):
            rule_id = (
                _optional_text(license_finding.get("Name"))
                or _optional_text(license_finding.get("License"))
                or "unknown"
            )
            title = (
                _optional_text(license_finding.get("Title"))
                or f"License finding: {rule_id}"
            )
            file_path = (
                _optional_text(license_finding.get("FilePath"))
                or _optional_text(license_finding.get("PkgPath"))
                or target
            )
            file_path = _artifact_path(file_path)
            findings.append(
                ScannerFinding(
                    scanner="trivy",
                    rule_id=rule_id,
                    title=title,
                    description=(
                        _optional_text(license_finding.get("Text"))
                        or _optional_text(license_finding.get("Category"))
                        or title
                    ),
                    severity=_severity(license_finding.get("Severity")),
                    file=file_path,
                    fingerprint=_fingerprint(
                        "trivy", rule_id, file_path, None, title
                    ),
                )
            )
    return findings


def aggregate_findings(
    semgrep_path: str | Path,
    trivy_path: str | Path,
    codeql_path: str | Path,
) -> list[ScannerFinding]:
    """Parse all reports and fail closed if any report is missing or invalid."""
    findings = (
        parse_semgrep(semgrep_path)
        + parse_trivy(trivy_path)
        + parse_codeql(codeql_path)
    )
    unique: dict[str, ScannerFinding] = {}
    for finding in findings:
        unique.setdefault(finding.fingerprint, finding)
    return list(unique.values())


def should_call_llm(findings: list[ScannerFinding]) -> bool:
    """Call the LLM only when the scanners returned no findings."""
    return not findings
