from pydantic import BaseModel, Field

from models.pr_context import PRContext
from models.pr_file import PRFile
from models.file_review import FileReview
from models.review_coverage import ReviewCoverage


class ReviewContext(BaseModel):
    pr: PRContext
    title: str
    description: str | None = None
    files: list[PRFile]
    coverage: ReviewCoverage | None = None
    file_reviews: list[FileReview] = Field(default_factory=list)