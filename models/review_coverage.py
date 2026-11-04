from pydantic import BaseModel


class ReviewCoverage(BaseModel):
    total_files: int
    selected_files: int
    files_with_patch: int
    files_without_patch: int
    files_truncated: int
    files_not_selected: int