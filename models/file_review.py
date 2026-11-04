from pydantic import BaseModel
from typing import Literal


class FileReview(BaseModel):
    filename: str

    status: Literal[
        "pending",
        "ready",
        "scanned",
        "reviewed",
        "skipped",
        "unsupported",
        "failed",
    ]

    reason: str | None = None