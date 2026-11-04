import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

import services.review_service as review_service_module
from models.pr_context import PRContext
from models.pr_file import PRFile
from models.review_finding import ReviewFinding
from models.review_result import ReviewResult
from models.scanner_finding import ScannerFinding
from services.context_builder import ContextBuilder
from services.finding_fingerprint import finding_fingerprint
from services.review_service import ReviewService


class _Session:
    async def __aenter__(self) -> "_Session":
        return self

    async def __aexit__(self, *args: object) -> None:
        return None


class _ExecutionRepository:
    def __init__(self) -> None:
        self.executions: list[object] = []
        self.update_error: Exception | None = None
        self.update_count = 0
        self.update_error_after = 0

    async def save(self, session: _Session, execution: object) -> int:
        self.executions.append(execution)
        return 1

    async def update(
        self,
        session: _Session,
        execution_id: int,
        execution: object,
    ) -> None:
        if (
            self.update_error is not None
            and self.update_count >= self.update_error_after
        ):
            raise self.update_error
        self.update_count += 1
        self.executions.append(execution)
        return None


class _FindingFingerprintRepository:
    def __init__(self, existing: set[str] | None = None) -> None:
        self.records = {
            fingerprint: "published" for fingerprint in (existing or set())
        }

    async def exists(
        self,
        session: _Session,
        repository: str,
        pr_number: int,
        fingerprint: str,
    ) -> bool:
        return fingerprint in self.records

    async def save_if_new(
        self,
        session: _Session,
        repository: str,
        pr_number: int,
        fingerprint: str,
    ) -> bool:
        if fingerprint in self.records:
            return False
        self.records[fingerprint] = "pending"
        return True

    async def claim_for_publication(
        self,
        session: _Session,
        repository: str,
        pr_number: int,
        fingerprint: str,
    ) -> bool:
        status = self.records.get(fingerprint)
        if status is None or status in {"pending", "failed"}:
            self.records[fingerprint] = "publishing"
            return True
        return False

    async def mark_publishing(
        self,
        session: _Session,
        repository: str,
        pr_number: int,
        fingerprint: str,
    ) -> None:
        self.records[fingerprint] = "publishing"

    async def mark_publishing_many(
        self,
        session: _Session,
        repository: str,
        pr_number: int,
        fingerprints: list[str],
    ) -> None:
        for fingerprint in fingerprints:
            self.records[fingerprint] = "publishing"

    async def mark_published(
        self,
        session: _Session,
        repository: str,
        pr_number: int,
        fingerprint: str,
        github_comment_id: str | None,
    ) -> None:
        self.records[fingerprint] = "published"

    async def mark_published_many(
        self,
        session: _Session,
        repository: str,
        pr_number: int,
        fingerprints: list[str],
        github_comment_id: str | None,
    ) -> None:
        for fingerprint in fingerprints:
            self.records[fingerprint] = "published"

    async def mark_failed(
        self,
        session: _Session,
        repository: str,
        pr_number: int,
        fingerprint: str,
    ) -> None:
        self.records[fingerprint] = "failed"

    async def mark_failed_many(
        self,
        session: _Session,
        repository: str,
        pr_number: int,
        fingerprints: list[str],
    ) -> None:
        for fingerprint in fingerprints:
            self.records[fingerprint] = "failed"


def _scanner_finding() -> ScannerFinding:
    return ScannerFinding(
        scanner="semgrep",
        rule_id="reviewops.python.dynamic-eval",
        title="Dynamic code evaluation",
        description="Dynamic code evaluation can execute untrusted code.",
        severity="high",
        file="example.py",
        line=1,
        fingerprint="scanner-fingerprint",
    )


def _make_service(
    llm_service: object,
    *,
    scanner_findings: list[ScannerFinding] | None = None,
    scanner_error: Exception | None = None,
) -> ReviewService:
    github_client = Mock()
    github_client.get_pull_request = AsyncMock(
        return_value={"title": "Example", "body": None}
    )
    github_client.get_pr_files = AsyncMock(
        return_value=[
            PRFile(
                filename="example.py",
                status="modified",
                additions=1,
                deletions=0,
                changes=1,
                patch="@@ -1 +1 @@\n+print('example')",
            )
        ]
    )
    github_client.create_review = AsyncMock()

    prompt_builder = Mock()
    prompt_builder.build_system_prompt.return_value = "system"
    prompt_builder.build_review_prompt.return_value = "review"

    scanner_runner = Mock()
    if scanner_error is not None:
        scanner_runner.scan_pull_request = AsyncMock(
            side_effect=scanner_error
        )
    else:
        scanner_runner.scan_pull_request = AsyncMock(
            return_value=(
                scanner_findings
                if scanner_findings is not None
                else []
            )
        )

    service = ReviewService(
        github_client=github_client,
        prompt_builder=prompt_builder,
        llm_service=llm_service,
        context_builder=ContextBuilder(),
        scanner_runner=scanner_runner,
    )
    service.execution_repository = _ExecutionRepository()
    service.finding_fingerprint_repository = (
        _FindingFingerprintRepository()
    )
    return service


def _finding() -> ReviewFinding:
    return ReviewFinding(
        file="example.py",
        line=1,
        severity="high",
        title="Unsafe example",
        description="The example has an unsafe operation.",
        recommendation="Use a safe operation.",
    )


def _pr_context() -> PRContext:
    return PRContext(
        owner="owner",
        repo="repo",
        pr_number=1,
        base_branch="main",
        head_branch="feature",
        head_sha="abc123",
    )


def test_review_retries_llm_but_publishes_review_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run_test() -> None:
        monkeypatch.setattr(
            review_service_module,
            "SessionLocal",
            lambda: _Session(),
        )
        monkeypatch.setattr(
            "services.retry_handler.asyncio.sleep",
            AsyncMock(),
        )

        llm_service = Mock()
        llm_service.review_code = AsyncMock(
            side_effect=[
                RuntimeError("temporary failure"),
                ReviewResult(findings=[_finding()]),
            ]
        )
        service = _make_service(llm_service)

        await service.review_pull_request(_pr_context())

        assert llm_service.review_code.await_count == 2
        service.github_client.create_review.assert_awaited_once()
        assert "Unsafe example" in (
            service.github_client.create_review.await_args.kwargs["body"]
        )
        record_statuses = (
            service.finding_fingerprint_repository.records.values()
        )
        assert list(record_statuses) == ["published"]

    asyncio.run(run_test())


def test_review_does_not_publish_after_all_llm_attempts_fail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run_test() -> None:
        monkeypatch.setattr(
            review_service_module,
            "SessionLocal",
            lambda: _Session(),
        )
        monkeypatch.setattr(
            "services.retry_handler.asyncio.sleep",
            AsyncMock(),
        )

        llm_service = Mock()
        llm_service.review_code = AsyncMock(
            side_effect=RuntimeError("permanent failure")
        )
        service = _make_service(llm_service)

        with pytest.raises(RuntimeError, match="permanent failure"):
            await service.review_pull_request(_pr_context())

        assert llm_service.review_code.await_count == 3
        service.github_client.create_review.assert_not_awaited()

    asyncio.run(run_test())


def test_existing_finding_is_not_included_in_github_review(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run_test() -> None:
        monkeypatch.setattr(
            review_service_module,
            "SessionLocal",
            lambda: _Session(),
        )

        llm_service = Mock()
        llm_service.review_code = AsyncMock(
            return_value=ReviewResult(findings=[_finding()])
        )
        service = _make_service(llm_service)
        service.finding_fingerprint_repository = _FindingFingerprintRepository(
            existing={finding_fingerprint(_finding())}
        )
        await service.review_pull_request(_pr_context())

        service.github_client.create_review.assert_not_awaited()

    asyncio.run(run_test())


def test_review_publishes_only_new_findings_in_comments_and_summary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run_test() -> None:
        monkeypatch.setattr(
            review_service_module,
            "SessionLocal",
            lambda: _Session(),
        )

        duplicate = _finding()
        new_finding = duplicate.model_copy(
            update={
                "title": "New finding",
                "description": "This issue has not been reported before.",
            }
        )
        llm_service = Mock()
        llm_service.review_code = AsyncMock(
            return_value=ReviewResult(
                findings=[duplicate, new_finding]
            )
        )
        service = _make_service(llm_service)
        service.finding_fingerprint_repository = _FindingFingerprintRepository(
            existing={finding_fingerprint(duplicate)}
        )

        await service.review_pull_request(_pr_context())

        service.github_client.create_review.assert_awaited_once()
        publication = service.github_client.create_review.await_args.kwargs
        assert "New finding" in publication["body"]
        assert "Unsafe example" not in publication["body"]
        assert len(publication["comments"]) == 1
        assert "New finding" in publication["comments"][0]["body"]

    asyncio.run(run_test())


def test_github_publication_failure_marks_new_finding_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run_test() -> None:
        monkeypatch.setattr(
            review_service_module,
            "SessionLocal",
            lambda: _Session(),
        )
        llm_service = Mock()
        llm_service.review_code = AsyncMock(
            return_value=ReviewResult(findings=[_finding()])
        )
        service = _make_service(llm_service)
        service.github_client.create_review.side_effect = RuntimeError(
            "GitHub unavailable"
        )

        with pytest.raises(RuntimeError, match="GitHub unavailable"):
            await service.review_pull_request(_pr_context())

        assert list(
            service.finding_fingerprint_repository.records.values()
        ) == ["failed"]

    asyncio.run(run_test())


def test_clean_scanner_results_call_llm_and_complete_review(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run_test() -> None:
        monkeypatch.setattr(
            review_service_module,
            "SessionLocal",
            lambda: _Session(),
        )
        llm_service = Mock()
        llm_service.review_code = AsyncMock(return_value=ReviewResult())
        service = _make_service(llm_service, scanner_findings=[])

        await service.review_pull_request(_pr_context())

        service.scanner_runner.scan_pull_request.assert_awaited_once()
        llm_service.review_code.assert_awaited_once()
        service.github_client.create_review.assert_not_awaited()
        execution = service.execution_repository.executions[-1]
        assert execution.status == "completed"
        assert execution.file_reviews[0].status == "reviewed"

    asyncio.run(run_test())


def test_scanner_failure_fails_review_without_calling_llm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run_test() -> None:
        monkeypatch.setattr(
            review_service_module,
            "SessionLocal",
            lambda: _Session(),
        )
        llm_service = Mock()
        llm_service.review_code = AsyncMock()
        service = _make_service(
            llm_service,
            scanner_error=RuntimeError("scanner execution failed"),
        )

        with pytest.raises(RuntimeError, match="scanner execution failed"):
            await service.review_pull_request(_pr_context())

        llm_service.review_code.assert_not_awaited()
        service.github_client.create_review.assert_not_awaited()
        execution = service.execution_repository.executions[-1]
        assert execution.status == "failed"
        assert execution.stage == "failed"
        assert execution.error_stage == "scanning"
        assert execution.error_type == "RuntimeError"

    asyncio.run(run_test())


def test_failure_persistence_error_does_not_hide_original_pipeline_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run_test() -> None:
        monkeypatch.setattr(
            review_service_module,
            "SessionLocal",
            lambda: _Session(),
        )
        llm_service = Mock()
        llm_service.review_code = AsyncMock()
        service = _make_service(
            llm_service,
            scanner_error=RuntimeError("scanner failed"),
        )
        service.execution_repository.update_error = RuntimeError(
            "database update failed"
        )
        service.execution_repository.update_error_after = 4

        with pytest.raises(RuntimeError, match="scanner failed"):
            await service.review_pull_request(_pr_context())

        llm_service.review_code.assert_not_awaited()
        execution = service.execution_repository.executions[0]
        assert execution.status == "failed"
        assert execution.error_stage == "scanning"
        assert execution.error_type == "RuntimeError"

    asyncio.run(run_test())


def test_failed_scanner_finding_is_retried_for_publication(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run_test() -> None:
        monkeypatch.setattr(
            review_service_module,
            "SessionLocal",
            lambda: _Session(),
        )
        llm_service = Mock()
        llm_service.review_code = AsyncMock()
        service = _make_service(
            llm_service,
            scanner_findings=[_scanner_finding()],
        )
        service.finding_fingerprint_repository.records[
            _scanner_finding().fingerprint
        ] = "failed"

        await service.review_pull_request(_pr_context())

        llm_service.review_code.assert_not_awaited()
        service.github_client.create_review.assert_awaited_once()
        assert (
            service.finding_fingerprint_repository.records[
                _scanner_finding().fingerprint
            ]
            == "published"
        )

    asyncio.run(run_test())


def test_scanner_findings_are_published_without_calling_llm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def run_test() -> None:
        monkeypatch.setattr(
            review_service_module,
            "SessionLocal",
            lambda: _Session(),
        )
        llm_service = Mock()
        llm_service.review_code = AsyncMock()
        service = _make_service(
            llm_service,
            scanner_findings=[_scanner_finding()],
        )

        await service.review_pull_request(_pr_context())

        llm_service.review_code.assert_not_awaited()
        service.prompt_builder.build_review_prompt.assert_not_called()
        service.github_client.create_review.assert_awaited_once()
        review = service.github_client.create_review.await_args.kwargs
        assert len(review["comments"]) == 1
        assert (
            "[semgrep] Dynamic code evaluation"
            in review["comments"][0]["body"]
        )
        assert "Dynamic code evaluation" in review["body"]
        execution = service.execution_repository.executions[-1]
        assert len(execution.scanner_findings) == 1
        assert execution.file_reviews[0].status == "scanned"

    asyncio.run(run_test())
