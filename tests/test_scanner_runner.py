import asyncio
import io
import json
import subprocess
import tarfile
from unittest.mock import AsyncMock, Mock, patch
from pathlib import Path

import pytest

from services.scanner_runner import (
    ScannerExecutionError,
    ScannerRunner,
)


def _archive(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, content in files.items():
            member = tarfile.TarInfo(name)
            member.size = len(content)
            archive.addfile(member, io.BytesIO(content))
    return buffer.getvalue()


def test_extracts_github_archive_without_top_level_directory(
    tmp_path: Path,
) -> None:
    destination = tmp_path / "source"
    destination.mkdir()

    ScannerRunner._extract_archive(
        _archive(
            {
                "owner-repo-sha/": b"",
                "owner-repo-sha/src/app.py": b"print('safe')\n",
            }
        ),
        destination,
    )

    assert (destination / "src" / "app.py").read_text(
        encoding="utf-8"
    ) == "print('safe')\n"


@pytest.mark.parametrize(
    "unsafe_name",
    [
        "../escape.py",
        "repo/../../escape.py",
        "/absolute/escape.py",
        "repo/C:/escape.py",
        "repo\\escape.py",
    ],
)
def test_rejects_unsafe_archive_paths(
    tmp_path: Path,
    unsafe_name: str,
) -> None:
    destination = tmp_path / "source"
    destination.mkdir()

    with pytest.raises(ScannerExecutionError, match="unsafe path"):
        ScannerRunner._extract_archive(
            _archive({unsafe_name: b"bad"}),
            destination,
        )


def test_rejects_symbolic_links_in_source_archive(
    tmp_path: Path,
) -> None:
    destination = tmp_path / "source"
    destination.mkdir()
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        link = tarfile.TarInfo("repo/link")
        link.type = tarfile.SYMTYPE
        link.linkname = "/etc/passwd"
        archive.addfile(link)

    with pytest.raises(ScannerExecutionError, match="unsupported file type"):
        ScannerRunner._extract_archive(buffer.getvalue(), destination)


def test_requires_every_scanner_to_succeed(tmp_path: Path) -> None:
    status_path = tmp_path / "scanner-status.json"
    status_path.write_text(
        json.dumps(
            {
                "status": "succeeded",
                "scanners": {
                    "semgrep": {"status": "succeeded"},
                    "trivy": {"status": "succeeded"},
                    "codeql": {"status": "succeeded"},
                    "codeql_analysis": {"status": "failed"},
                },
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ScannerExecutionError, match="codeql_analysis"):
        ScannerRunner._verify_status(status_path)


def test_cancelling_scan_stops_docker_and_removes_container(
    tmp_path: Path,
) -> None:
    async def run_test() -> None:
        runner = ScannerRunner(github_client=Mock())
        process = Mock()
        process.returncode = None
        process.poll.return_value = None
        process.communicate.side_effect = asyncio.CancelledError()
        process.kill = Mock()

        async def fake_to_thread(func, *args, **kwargs):
            if func is subprocess.Popen:
                return process
            return func(*args, **kwargs)

        with (
            patch(
                "services.scanner_runner.subprocess.Popen",
                return_value=process,
            ),
            patch(
                "services.scanner_runner.asyncio.to_thread",
                new=fake_to_thread,
            ),
            patch.object(
                runner,
                "_remove_timed_out_container",
                new=AsyncMock(),
            ) as remove_container,
        ):
            with pytest.raises(asyncio.CancelledError):
                await runner._run_container(tmp_path, tmp_path)

        process.kill.assert_called_once()
        remove_container.assert_awaited_once()

    loop = asyncio.SelectorEventLoop()
    try:
        loop.run_until_complete(run_test())
    finally:
        loop.close()
