import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Literal

from database import SessionLocal
from models.pr_context import PRContext
from models.review_context import ReviewContext
from models.review_execution import ReviewExecution, ReviewStage
from models.review_finding import ReviewFinding
from models.review_result import ReviewResult
from models.scanner_finding import ScannerFinding
from repositories.review_execution_repository import (
    ReviewExecutionRepository,
)
from repositories.finding_fingerprint_repository import (
    FindingFingerprintRepository,
)
from repositories.webhook_delivery_repository import (
    WebhookDeliveryRepository,
)
from services.comment_utils import finding_to_comment, get_commentable_lines
from services.finding_fingerprint import finding_fingerprint
from services.retry_handler import retry_async
from services.scanner_result_aggregator import should_call_llm
from services.scanner_runner import ScannerRunner


logger = logging.getLogger(__name__)
SCANNER_SEVERITIES: dict[
    str, Literal["critical", "high", "medium", "low"]
] = {
    "critical": "critical",
    "high": "high",
    "medium": "medium",
    "low": "low",
}


class ReviewService:
    def __init__(
        self,
        github_client: Any,
        prompt_builder: Any,
        llm_service: Any,
        context_builder: Any,
        scanner_runner: ScannerRunner,
    ) -> None:
        self.github_client = github_client
        self.prompt_builder = prompt_builder
        self.llm_service = llm_service
        self.context_builder = context_builder
        self.scanner_runner = scanner_runner
        self.execution_repository = ReviewExecutionRepository()
        self.finding_fingerprint_repository = FindingFingerprintRepository()
        self.delivery_repository = WebhookDeliveryRepository()

    async def review_pull_request(
        self,
        pr_context: PRContext,
        delivery_id: str | None = None,
    ) -> None:
        execution = ReviewExecution(
            repository=f"{pr_context.owner}/{pr_context.repo}",
            pr_number=pr_context.pr_number,
            head_sha=pr_context.head_sha,
        )
        execution_id: int | None = None
        stage: ReviewStage = "saving_execution"
        repository = f"{pr_context.owner}/{pr_context.repo}"
        selected_fingerprints: list[str] = []
        publication_confirmed = False
        review_context: ReviewContext | None = None
        try:
            async with SessionLocal() as session:
                execution_id = await self.execution_repository.save(
                    session=session,
                    execution=execution,
                )

            stage = "fetching_pull_request"
            await self._set_execution_stage(execution_id, execution, stage)
            pr = await self.github_client.get_pull_request(
                owner=pr_context.owner,
                repo=pr_context.repo,
                pr_number=pr_context.pr_number,
            )

            stage = "fetching_files"
            await self._set_execution_stage(execution_id, execution, stage)
            files = await self.github_client.get_pr_files(
                owner=pr_context.owner,
                repo=pr_context.repo,
                pr_number=pr_context.pr_number,
            )

            stage = "building_context"
            await self._set_execution_stage(execution_id, execution, stage)
            review_context = self.context_builder.build(
                ReviewContext(
                    pr=pr_context,
                    title=pr.get("title", ""),
                    description=pr.get("body"),
                    files=files,
                )
            )

            stage = "scanning"
            await self._set_execution_stage(execution_id, execution, stage)
            scanner_findings: list[ScannerFinding] = (
                await self.scanner_runner.scan_pull_request(pr_context)
            )
            execution.scanner_findings = scanner_findings
            reviewed_filenames = {
                file.filename
                for file in review_context.files
                if file.patch_available
            }
            if should_call_llm(scanner_findings):
                stage = "reviewing_with_llm"
                await self._set_execution_stage(execution_id, execution, stage)
                result = await retry_async(
                    lambda: self.llm_service.review_code(
                        system_prompt=self.prompt_builder.build_system_prompt(),
                        review_prompt=self.prompt_builder.build_review_prompt(
                            review_context,
                            scanner_findings=scanner_findings,
                        ),
                    )
                )
                review_context.file_reviews = (
                    self.context_builder.file_status_tracker.mark_reviewed(
                        file_reviews=review_context.file_reviews,
                        reviewed_filenames=reviewed_filenames,
                    )
                )
            else:
                logger.info(
                    "Skipping LLM review for %s#%s: scanners found %s findings",
                    pr_context.repo,
                    pr_context.pr_number,
                    len(scanner_findings),
                )
                result = ReviewResult(
                    findings=[
                        self._scanner_finding_to_review_finding(finding)
                        for finding in scanner_findings
                    ]
                )
                review_context.file_reviews = (
                    self.context_builder.file_status_tracker.mark_scanned(
                        file_reviews=review_context.file_reviews,
                        scanned_filenames=reviewed_filenames,
                    )
                )

            execution.findings = result.findings
            execution.file_reviews = review_context.file_reviews
            execution.status = self._execution_status(execution.file_reviews)

            selected_findings: list[ReviewFinding] = []
            stage = "preparing_publication"
            await self._set_execution_stage(execution_id, execution, stage)
            async with SessionLocal() as session:
                for index, finding in enumerate(result.findings):
                    fingerprint = (
                        scanner_findings[index].fingerprint
                        if scanner_findings
                        else finding_fingerprint(finding)
                    )
                    claimed = await self.finding_fingerprint_repository.claim_for_publication(
                        session=session,
                        repository=repository,
                        pr_number=pr_context.pr_number,
                        fingerprint=fingerprint,
                    )
                    if claimed:
                        selected_findings.append(finding)
                        selected_fingerprints.append(fingerprint)

            comments = self._inline_comments(
                findings=selected_findings,
                review_context=review_context,
            )
            if selected_findings:
                stage = "publishing"
                await self._set_execution_stage(execution_id, execution, stage)
                try:
                    await self.github_client.create_review(
                        owner=pr_context.owner,
                        repo=pr_context.repo,
                        pr_number=pr_context.pr_number,
                        commit_id=pr_context.head_sha,
                        comments=comments,
                        body=self._review_body(selected_findings),
                    )
                    publication_confirmed = True
                except Exception:
                    logger.exception(
                        "GitHub review publication failed for %s#%s",
                        pr_context.repo,
                        pr_context.pr_number,
                    )
                    async with SessionLocal() as session:
                        try:
                            await self.finding_fingerprint_repository.mark_failed_many(
                                session=session,
                                repository=repository,
                                pr_number=pr_context.pr_number,
                                fingerprints=selected_fingerprints,
                            )
                        except Exception:
                            logger.exception(
                                "Could not mark findings as failed for %s#%s",
                                pr_context.repo,
                                pr_context.pr_number,
                            )
                    raise

                async with SessionLocal() as session:
                    await self.finding_fingerprint_repository.mark_published_many(
                        session=session,
                        repository=repository,
                        pr_number=pr_context.pr_number,
                        fingerprints=selected_fingerprints,
                        github_comment_id=None,
                    )

            stage = "persisting_completion"
            await self._set_execution_stage(execution_id, execution, stage)
            execution.finished_at = datetime.now(timezone.utc)
            async with SessionLocal() as session:
                await self.execution_repository.update(
                    session=session,
                    execution_id=execution_id,
                    execution=execution,
                )

            stage = "updating_delivery"
            await self._set_execution_stage(execution_id, execution, stage)
            await self._set_delivery_status(delivery_id, "completed")
            stage = "completed"
            await self._set_execution_stage(execution_id, execution, stage)
            logger.info(
                "Completed review for %s#%s with status %s",
                pr_context.repo,
                pr_context.pr_number,
                execution.status,
            )
        except asyncio.CancelledError as exc:
            await self._record_failure(
                execution_id,
                execution,
                review_context,
                pr_context,
                delivery_id,
                stage,
                exc,
                repository,
                selected_fingerprints,
                publication_confirmed,
            )
            raise
        except Exception as exc:
            await self._record_failure(
                execution_id,
                execution,
                review_context,
                pr_context,
                delivery_id,
                stage,
                exc,
                repository,
                selected_fingerprints,
                publication_confirmed,
            )
            raise

    async def _set_execution_stage(
        self,
        execution_id: int | None,
        execution: ReviewExecution,
        stage: ReviewStage,
    ) -> None:
        execution.stage = stage
        if execution_id is None:
            raise RuntimeError("Cannot update a review execution before saving it.")
        async with SessionLocal() as session:
            await self.execution_repository.update(
                session=session,
                execution_id=execution_id,
                execution=execution,
            )

    async def _record_failure(
        self,
        execution_id: int | None,
        execution: ReviewExecution,
        review_context: ReviewContext | None,
        pr_context: PRContext,
        delivery_id: str | None,
        stage: ReviewStage,
        error: BaseException,
        repository: str,
        claimed_fingerprints: list[str],
        publication_confirmed: bool,
    ) -> None:
        execution.stage = "failed"
        execution.error_stage = stage
        execution.error_type = type(error).__name__
        execution.status = "failed"
        execution.finished_at = datetime.now(timezone.utc)
        if review_context is not None:
            attempted_filenames = {
                file.filename
                for file in review_context.files
                if file.patch_available
            }
            try:
                review_context.file_reviews = (
                    self.context_builder.file_status_tracker.mark_failed(
                        file_reviews=review_context.file_reviews,
                        attempted_filenames=attempted_filenames,
                        reason=f"Review failed during {stage}: "
                        f"{type(error).__name__}",
                    )
                )
                execution.file_reviews = review_context.file_reviews
            except Exception:
                logger.exception(
                    "Could not update file review statuses after failure "
                    "for %s#%s",
                    pr_context.repo,
                    pr_context.pr_number,
                )

        if claimed_fingerprints and not publication_confirmed:
            try:
                async with SessionLocal() as session:
                    await self.finding_fingerprint_repository.mark_failed_many(
                        session=session,
                        repository=repository,
                        pr_number=pr_context.pr_number,
                        fingerprints=claimed_fingerprints,
                    )
            except Exception:
                logger.exception(
                    "Could not release finding publication claims for %s#%s",
                    pr_context.repo,
                    pr_context.pr_number,
                )

        if execution_id is not None:
            try:
                async with SessionLocal() as session:
                    await self.execution_repository.update(
                        session=session,
                        execution_id=execution_id,
                        execution=execution,
                    )
            except Exception:
                logger.exception(
                    "Could not persist failure for %s#%s at %s",
                    pr_context.repo,
                    pr_context.pr_number,
                    stage,
                )
        try:
            await self._set_delivery_status(delivery_id, "failed")
        except Exception:
            logger.exception(
                "Could not mark webhook delivery as failed for %s#%s",
                pr_context.repo,
                pr_context.pr_number,
            )
        logger.error(
            "Review failed for %s#%s during %s (%s)",
            pr_context.repo,
            pr_context.pr_number,
            stage,
            type(error).__name__,
            exc_info=(type(error), error, error.__traceback__),
        )

    async def _set_delivery_status(
        self,
        delivery_id: str | None,
        status: str,
    ) -> None:
        if delivery_id is None:
            return
        async with SessionLocal() as session:
            await self.delivery_repository.update_status(
                session=session,
                delivery_id=delivery_id,
                status=status,
            )

    @staticmethod
    def _execution_status(file_reviews: list[Any]) -> str:
        if any(
            file_review.status
            in {"failed", "skipped", "unsupported", "pending"}
            for file_review in file_reviews
        ):
            return "partial"
        return "completed"

    @staticmethod
    def _inline_comments(
        findings: list[ReviewFinding],
        review_context: ReviewContext,
    ) -> list[dict[str, object]]:
        commentable_lines = {
            file.filename: get_commentable_lines(file.patch or "")
            for file in review_context.files
        }
        return [
            finding_to_comment(finding)
            for finding in findings
            if finding.line is not None
            and finding.line in commentable_lines.get(finding.file, set())
        ]

    @staticmethod
    def _scanner_finding_to_review_finding(
        finding: ScannerFinding,
    ) -> ReviewFinding:
        severity = SCANNER_SEVERITIES.get(finding.severity.lower())
        if severity is None:
            logger.warning(
                "Scanner %s returned unsupported severity %r for %s",
                finding.scanner,
                finding.severity,
                finding.rule_id,
            )
            severity = "low"
        return ReviewFinding(
            file=finding.file or "unknown",
            line=finding.line,
            severity=severity,
            title=f"[{finding.scanner}] {finding.title}",
            description=(
                f"{finding.description}\n\n"
                f"Detected by {finding.scanner} rule `{finding.rule_id}`."
            ),
            recommendation="",
        )

    @staticmethod
    def _review_body(findings: list[ReviewFinding]) -> str:
        if not findings:
            return "ReviewOps: no actionable findings."
        summary = ["ReviewOps automated review findings:"]
        summary.extend(
            f"- [{finding.severity.upper()}] {finding.file}"
            f"{f':{finding.line}' if finding.line is not None else ''}: "
            f"{finding.title} — {finding.description}"
            for finding in findings
        )
        return "\n".join(summary)
