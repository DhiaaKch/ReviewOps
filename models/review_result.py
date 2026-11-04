from pydantic import BaseModel, Field

from models.review_finding import ReviewFinding


class ReviewResult(BaseModel):
    findings: list[ReviewFinding] = Field(default_factory=list)