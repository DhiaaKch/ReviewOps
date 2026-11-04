from models.pr_file import PRFile
from models.review_context import ReviewContext
from models.review_coverage import ReviewCoverage
from services.file_status_tracker import FileStatusTracker


class ContextBuilder:
    MAX_FILES = 20
    MAX_PATCH_CHARS = 12_000

    def __init__(self) -> None:
        self.file_status_tracker = FileStatusTracker()

    def build(self, context: ReviewContext) -> ReviewContext:
        original_files = context.files
        reviewable_files = [
            file for file in original_files if self._is_reviewable(file)
        ]
        reviewable_files.sort(key=self._score_file, reverse=True)

        selected_files = [
            self._limit_patch(file)
            for file in reviewable_files[: self.MAX_FILES]
        ]
        selected_names = {file.filename for file in selected_files}
        coverage = ReviewCoverage(
            total_files=len(original_files),
            selected_files=len(selected_files),
            files_with_patch=sum(file.patch_available for file in selected_files),
            files_without_patch=sum(
                not file.patch_available for file in selected_files
            ),
            files_truncated=sum(file.patch_truncated for file in selected_files),
            files_not_selected=len(original_files) - len(selected_files),
        )
        file_reviews = [
            self.file_status_tracker.classify(
                file=file,
                selected=file.filename in selected_names,
            )
            for file in original_files
        ]

        return context.model_copy(
            update={
                "files": selected_files,
                "coverage": coverage,
                "file_reviews": file_reviews,
            }
        )

    def _limit_patch(self, file: PRFile) -> PRFile:
        if not file.patch or len(file.patch) <= self.MAX_PATCH_CHARS:
            return file

        marker = "\n\n[PATCH TRUNCATED: remaining content was not included]"
        truncated_patch = file.patch[: self.MAX_PATCH_CHARS - len(marker)] + marker
        return file.model_copy(
            update={"patch": truncated_patch, "patch_truncated": True}
        )

    @staticmethod
    def _is_reviewable(file: PRFile) -> bool:
        return file.status != "removed"

    @staticmethod
    def _score_file(file: PRFile) -> tuple[int, int, int]:
        return (
            int(file.patch_available),
            file.changes,
            file.additions + file.deletions,
        )
