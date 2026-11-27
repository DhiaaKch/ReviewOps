import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SOURCE_ROOT = Path("/workspace/source")
REPORT_ROOT = Path("/reports")
TRIVY_DATABASE_ROOT = Path("/opt/trivy-cache/db")
TRIVY_JAVA_DATABASE_ROOT = Path("/opt/trivy-cache/java-db")
TRIVY_CACHE_ROOT = Path("/tmp/trivy-cache")
MAX_ERROR_TEXT = 4000


def _run(
    scanner: str,
    command: list[str],
    *,
    accepted_exit_codes: set[int],
) -> dict[str, Any]:
    error_file_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w+b",
            dir="/tmp",
            prefix=f"{scanner}-stderr-",
            delete=False,
        ) as error_file:
            error_file_path = error_file.name
            completed = subprocess.run(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=error_file,
                check=False,
                timeout=900,
            )
        with open(error_file_path, "rb") as error_file:
            error_file.seek(0, os.SEEK_END)
            error_size = error_file.tell()
            error_file.seek(max(0, error_size - MAX_ERROR_TEXT))
            error_text = error_file.read().decode("utf-8", errors="replace")

        successful = completed.returncode in accepted_exit_codes
        return {
            "status": "succeeded" if successful else "failed",
            "exit_code": completed.returncode,
            "error": None if successful else error_text[-MAX_ERROR_TEXT:],
        }
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {
            "status": "failed",
            "exit_code": None,
            "error": f"{type(exc).__name__}: {exc}",
        }
    finally:
        if error_file_path:
            try:
                os.unlink(error_file_path)
            except FileNotFoundError:
                pass


def _trivy_database_is_fresh() -> bool:
    for database_root in (
        TRIVY_DATABASE_ROOT,
        TRIVY_JAVA_DATABASE_ROOT,
    ):
        try:
            metadata = json.loads(
                (database_root / "metadata.json").read_text(
                    encoding="utf-8"
                )
            )
            updated_at = datetime.fromisoformat(
                metadata["UpdatedAt"].replace("Z", "+00:00")
            )
        except (
            OSError,
            KeyError,
            TypeError,
            ValueError,
            json.JSONDecodeError,
        ):
            return False
        if updated_at.tzinfo is None:
            updated_at = updated_at.replace(tzinfo=timezone.utc)
        age = datetime.now(timezone.utc) - updated_at
        if age.total_seconds() > 14 * 24 * 60 * 60:
            return False
    return True


def _scan_commands() -> list[tuple[str, list[str], set[int]]]:
    return [
        (
            "semgrep",
            [
                "semgrep",
                "scan",
                "--config",
                "/opt/scanner/semgrep_rules.yml",
                "--json",
                "--output",
                str(REPORT_ROOT / "semgrep.json"),
                "--no-git-ignore",
                "--metrics=off",
                str(SOURCE_ROOT),
            ],
            {0, 1},
        ),
        (
            "trivy",
            [
                "trivy",
                "fs",
                "--skip-db-update",
                "--skip-java-db-update",
                "--skip-check-update",
                "--offline-scan",
                "--ignorefile",
                "/opt/scanner/trivyignore",
                "--scanners",
                "vuln,misconfig,secret,license",
                "--format",
                "json",
                "--output",
                str(REPORT_ROOT / "trivy.json"),
                str(SOURCE_ROOT),
            ],
            {0},
        ),
        (
            "codeql",
            [
                "/opt/codeql/codeql",
                "database",
                "create",
                str(REPORT_ROOT / "codeql-db"),
                "--language=python",
                "--source-root",
                str(SOURCE_ROOT),
                "--build-mode=none",
                "--overwrite",
            ],
            {0},
        ),
    ]


def _run_codeql_analysis() -> dict[str, Any]:
    return _run(
        "codeql",
        [
            "/opt/codeql/codeql",
            "database",
            "analyze",
            str(REPORT_ROOT / "codeql-db"),
            "codeql/python-queries:codeql-suites/python-security-extended.qls",
            "--search-path=/opt/codeql/qlpacks",
            "--format=sarif-latest",
            "--output",
            str(REPORT_ROOT / "codeql.sarif"),
            "--threads=2",
            "--ram=2048",
        ],
        accepted_exit_codes={0},
    )


def main() -> int:
    REPORT_ROOT.mkdir(parents=True, exist_ok=True)
    TRIVY_CACHE_ROOT.mkdir(parents=True, exist_ok=True)
    (TRIVY_CACHE_ROOT / "db").symlink_to(
        TRIVY_DATABASE_ROOT,
        target_is_directory=True,
    )
    (TRIVY_CACHE_ROOT / "java-db").symlink_to(
        TRIVY_JAVA_DATABASE_ROOT,
        target_is_directory=True,
    )
    os.environ["TRIVY_CACHE_DIR"] = str(TRIVY_CACHE_ROOT)
    statuses: dict[str, Any] = {
        "started_at": datetime.now(timezone.utc).isoformat(),
        "scanners": {},
    }
    overall_success = True

    if not SOURCE_ROOT.is_dir():
        statuses["scanners"]["input"] = {
            "status": "failed",
            "exit_code": None,
            "error": "Source directory is missing.",
        }
        overall_success = False

    if not _trivy_database_is_fresh():
        statuses["scanners"]["trivy"] = {
            "status": "failed",
            "exit_code": None,
            "error": "Bundled Trivy vulnerability database is missing or older than 14 days; rebuild the scanner image.",
        }
        overall_success = False

    if overall_success:
        for scanner, command, accepted_exit_codes in _scan_commands():
            result = _run(
                scanner,
                command,
                accepted_exit_codes=accepted_exit_codes,
            )
            statuses["scanners"][scanner] = result
            if result["status"] != "succeeded":
                overall_success = False

        if statuses["scanners"].get("codeql", {}).get("status") == "succeeded":
            result = _run_codeql_analysis()
            statuses["scanners"]["codeql_analysis"] = result
            if result["status"] != "succeeded":
                overall_success = False

    statuses["finished_at"] = datetime.now(timezone.utc).isoformat()
    statuses["status"] = "succeeded" if overall_success else "failed"
    status_path = REPORT_ROOT / "scanner-status.json"
    status_path.write_text(
        json.dumps(statuses, indent=2),
        encoding="utf-8",
    )
    return 0 if overall_success else 1


if __name__ == "__main__":
    sys.exit(main())
