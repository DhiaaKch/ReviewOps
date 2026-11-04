from pydantic import BaseModel
from typing import Literal


class ReviewFinding(BaseModel):
    file: str
    line: int | None = None
    severity: Literal["critical", "high", "medium", "low"]
    title: str
    description: str
    recommendation: str