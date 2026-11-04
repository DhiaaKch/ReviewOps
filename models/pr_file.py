from pydantic import BaseModel


class PRFile(BaseModel):
    filename: str
    status: str
    additions: int
    deletions: int
    changes: int
    patch: str | None = None
    patch_truncated: bool = False
    patch_available: bool = True