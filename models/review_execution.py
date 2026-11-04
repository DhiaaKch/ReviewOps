
from datetime import datetime, timezone
from typing import Literal, TypeAlias

from pydantic import BaseModel, Field

from models.review_finding import ReviewFinding
from models.file_review import FileReview
from models.scanner_finding import ScannerFinding


ReviewStage: TypeAlias = Literal[
    "saving_execution",
    "fetching_pull_request",
    "fetching_files",
    "building_context",
    "scanning",
    "reviewing_with_llm",
    "preparing_publication",
    "publishing",
    "persisting_completion",
    "updating_delivery",
    "completed",
    "failed",
]


class ReviewExecution(BaseModel):
    repository: str
    pr_number: int
    head_sha: str

    status: Literal[
        "running",
        "completed",
        "partial",
        "failed",
    ] = "running"
    stage: ReviewStage = "saving_execution"

    findings: list[ReviewFinding] = Field(default_factory=list)
    scanner_findings: list[ScannerFinding] = Field(default_factory=list)
    file_reviews: list[FileReview] = Field(default_factory=list)

    error_stage: str | None = None
    error_type: str | None = None

    started_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    finished_at: datetime | None = None
