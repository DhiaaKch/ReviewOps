import asyncio
import io
import json
import logging
import os
import shutil
import subprocess
import tarfile
import tempfile
import uuid
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from typing import Any

from models.pr_context import PRContext
from models.scanner_finding import ScannerFinding
from services.scanner_result_aggregator import (
    ScannerReportError,
    aggregate_findings,
)


logger = logging.getLogger(__name__)


class ScannerExecutionError(RuntimeError):
    """Raised when a scanner cannot complete successfully."""


class ScannerRunner:
    IMAGE = "reviewops-scanner:dev"
    MAX_ARCHIVE_BYTES = 250 * 1024 * 1024
    MAX_EXTRACTED_BYTES = 500 * 1024 * 1024
    MAX_ARCHIVE_MEMBERS = 100_000
    DOCKER_TIMEOUT_SECONDS = 30 * 60

    def __init__(
        self,
        github_client: Any,
        *,
        image: str | None = None,
        docker_executable: str = "docker",
        archive_provider: Callable[[PRContext], Any] | None = None,
    ) -> None:
        self.github_client = github_client
        self.image = image or os.getenv("SCANNER_IMAGE", self.IMAGE)
        self.docker_executable = docker_executable
        self.archive_provider = (
            archive_provider or github_client.get_pr_source_archive
        )
        self._semaphore = asyncio.Semaphore(1)

    async def scan_pull_request(
        self,
        pr_context: PRContext,
    ) -> list[ScannerFinding]:
        async with self._semaphore:
            return await self._scan_pull_request(pr_context)

    async def _scan_pull_request(
        self,
        pr_context: PRContext,
    ) -> list[ScannerFinding]:
        archive = await self.archive_provider(pr_context)
        if not isinstance(archive, bytes) or not archive:
            raise ScannerExecutionError(
                "GitHub did not provide a usable source archive."
            )
        if len(archive) > self.MAX_ARCHIVE_BYTES:
            raise ScannerExecutionError(
                "Pull request source archive exceeds the size limit."
            )

        with tempfile.TemporaryDirectory(prefix="reviewops-scan-") as temp:
            root = Path(temp)
            source_root = root / "source"
            report_root = root / "reports"
            source_root.mkdir()
            report_root.mkdir()
            await asyncio.to_thread(
                self._extract_archive,
                archive,
                source_root,
            )
            await self._run_container(source_root, report_root)
            self._verify_status(report_root / "scanner-status.json")
            try:
                return aggregate_findings(
                    report_root / "semgrep.json",
                    report_root / "trivy.json",
                    report_root / "codeql.sarif",
                )
            except ScannerReportError as exc:
                raise ScannerExecutionError(
                    "Scanner reports were missing or invalid; the scan is incomplete."
                ) from exc

    @classmethod
    def _extract_archive(cls, archive: bytes, destination: Path) -> None:
        extracted_bytes = 0
        member_count = 0
        try:
            with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
                for member in tar:
                    member_count += 1
                    if member_count > cls.MAX_ARCHIVE_MEMBERS:
                        raise ScannerExecutionError(
                            "Pull request archive contains too many files."
                        )
                    relative_path = cls._safe_archive_path(member.name)
                    if relative_path is None:
                        continue

                    target = destination.joinpath(*relative_path.parts)
                    try:
                        target.resolve().relative_to(destination.resolve())
                    except ValueError as exc:
                        raise ScannerExecutionError(
                            "Pull request archive contains an unsafe path."
                        ) from exc

                    if member.isdir():
                        target.mkdir(parents=True, exist_ok=True)
                        continue
                    if not member.isfile() or member.size < 0:
                        raise ScannerExecutionError(
                            "Pull request archive contains an unsupported file type."
                        )

                    extracted_bytes += member.size
                    if extracted_bytes > cls.MAX_EXTRACTED_BYTES:
                        raise ScannerExecutionError(
                            "Expanded pull request source exceeds the size limit."
                        )
                    target.parent.mkdir(parents=True, exist_ok=True)
                    source_file = tar.extractfile(member)
                    if source_file is None:
                        raise ScannerExecutionError(
                            "Could not read a file from the pull request archive."
                        )
                    with source_file, target.open("xb") as target_file:
                        shutil.copyfileobj(
                            source_file,
                            target_file,
                            length=1024 * 1024,
                        )
                    target.chmod(0o644)
        except (tarfile.TarError, OSError) as exc:
            raise ScannerExecutionError(
                "Could not safely extract the pull request source archive."
            ) from exc

        if not any(path.is_file() for path in destination.rglob("*")):
            raise ScannerExecutionError(
                "Pull request source archive contained no files."
            )

    @staticmethod
    def _safe_archive_path(member_name: str) -> PurePosixPath | None:
        if (
            not member_name
            or member_name.startswith(("/", "\\"))
            or "\\" in member_name
        ):
            raise ScannerExecutionError(
                "Pull request archive contains an unsafe path."
            )
        path = PurePosixPath(member_name)
        if path.is_absolute() or any(
            part in {"", ".", ".."} or ":" in part for part in path.parts
        ):
            raise ScannerExecutionError(
                "Pull request archive contains an unsafe path."
            )
        if len(path.parts) < 2:
            return None
        relative = PurePosixPath(*path.parts[1:])
        if not relative.parts:
            return None
        return relative

    async def _run_container(
        self,
        source_root: Path,
        report_root: Path,
    ) -> None:
        source = source_root.resolve().as_posix()
        reports = report_root.resolve().as_posix()
        if "," in source or "," in reports:
            raise ScannerExecutionError(
                "Docker bind-mount paths cannot contain commas."
            )
        container_name = f"reviewops-scan-{uuid.uuid4().hex}"
        command = [
            self.docker_executable,
            "run",
            "--rm",
            "--name",
            container_name,
            "--pull=never",
            "--network=none",
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--pids-limit=256",
            "--memory=4g",
            "--cpus=2",
            "--user=10001:10001",
            "--tmpfs=/tmp:rw,noexec,nosuid,size=1g,uid=10001,gid=10001",
            f"--mount=type=bind,source={source},target=/workspace/source,readonly",
            f"--mount=type=bind,source={reports},target=/reports",
            self.image,
        ]
        try:
            process = await asyncio.to_thread(
                subprocess.Popen,
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
        except OSError as exc:
            raise ScannerExecutionError(
                "Could not start Docker for the isolated scanner run."
            ) from exc

        communicate_task = asyncio.create_task(
            asyncio.to_thread(process.communicate)
        )
        try:
            stdout, stderr = await asyncio.wait_for(
                asyncio.shield(communicate_task),
                timeout=self.DOCKER_TIMEOUT_SECONDS,
            )
        except TimeoutError as exc:
            await self._stop_docker_process(process, communicate_task)
            await self._remove_timed_out_container(container_name)
            raise ScannerExecutionError(
                "Scanner container exceeded its 30-minute time limit."
            ) from exc
        except asyncio.CancelledError:
            await self._stop_docker_process(process, communicate_task)
            await self._remove_timed_out_container(container_name)
            raise

        if process.returncode != 0:
            details = stderr.decode("utf-8", errors="replace")[-4000:]
            try:
                status_output = json.loads(
                    (report_root / "scanner-status.json").read_text(
                        encoding="utf-8"
                    )
                )
            except (OSError, UnicodeError, json.JSONDecodeError):
                scanner_errors = ""
            else:
                scanner_errors = self._status_errors(status_output)
            logger.error(
                "Scanner container exited with status %s: %s %s",
                process.returncode,
                scanner_errors,
                details,
            )
            raise ScannerExecutionError(
                f"Scanner container failed with exit code {process.returncode}"
                + (f": {scanner_errors}" if scanner_errors else ".")
            )
        if stdout:
            logger.debug("Scanner container output: %s", stdout[-1000:])

    @staticmethod
    async def _stop_docker_process(
        process: subprocess.Popen[bytes],
        communicate_task: asyncio.Task[tuple[bytes | None, bytes | None]],
    ) -> None:
        if process.poll() is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
        try:
            await asyncio.wait_for(
                asyncio.shield(communicate_task),
                timeout=30,
            )
        except TimeoutError:
            logger.error("Timed out waiting for the Docker client to stop")
        except asyncio.CancelledError:
            pass

    async def _remove_timed_out_container(self, container_name: str) -> None:
        try:
            cleanup = await asyncio.to_thread(
                subprocess.Popen,
                [
                    self.docker_executable,
                    "rm",
                    "--force",
                    container_name,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
        except OSError:
            logger.exception(
                "Could not start cleanup for timed-out scanner container %s",
                container_name,
            )
            return
        communicate_task = asyncio.create_task(
            asyncio.to_thread(cleanup.communicate)
        )
        try:
            _, stderr = await asyncio.wait_for(
                asyncio.shield(communicate_task),
                timeout=30,
            )
        except TimeoutError:
            await self._stop_docker_process(cleanup, communicate_task)
            logger.error(
                "Timed out cleaning up scanner container %s",
                container_name,
            )
            return
        if cleanup.returncode != 0:
            logger.warning(
                "Could not remove scanner container %s: %s",
                container_name,
                stderr.decode("utf-8", errors="replace")[-1000:],
            )

    @staticmethod
    def _verify_status(status_path: Path) -> None:
        try:
            status = json.loads(status_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ScannerExecutionError(
                "Scanner status report is missing or invalid."
            ) from exc
        if not isinstance(status, dict) or status.get("status") != "succeeded":
            details = ScannerRunner._status_errors(status)
            raise ScannerExecutionError(
                "One or more scanners failed; the pull request cannot be "
                "treated as clean."
                + (f" {details}" if details else "")
            )
        scanner_statuses = status.get("scanners")
        if not isinstance(scanner_statuses, dict):
            raise ScannerExecutionError("Scanner status report is incomplete.")
        for scanner in ("semgrep", "trivy", "codeql", "codeql_analysis"):
            result = scanner_statuses.get(scanner)
            if not isinstance(result, dict) or result.get("status") != "succeeded":
                raise ScannerExecutionError(
                    f"The {scanner} scanner did not complete successfully."
                )

    @staticmethod
    def _status_errors(status: Any) -> str:
        if not isinstance(status, dict):
            return ""
        scanners = status.get("scanners")
        if not isinstance(scanners, dict):
            return ""
        errors = [
            f"{name}: {result.get('error')}"
            for name, result in scanners.items()
            if isinstance(result, dict)
            and result.get("status") != "succeeded"
            and result.get("error")
        ]
        return "; ".join(errors)
