from models.file_review import FileReview
from models.pr_file import PRFile


class FileStatusTracker:
    def classify(self, file: PRFile, selected: bool) -> FileReview:
        if file.status == "removed":
            return FileReview(
                filename=file.filename,
                status="skipped",
                reason="Removed files are excluded from review.",
            )
        if not selected:
            return FileReview(
                filename=file.filename,
                status="skipped",
                reason="Excluded by context selection limits.",
            )
        if not file.patch_available:
            return FileReview(
                filename=file.filename,
                status="unsupported",
                reason="No textual patch is available.",
            )
        return FileReview(filename=file.filename, status="ready")

    def mark_reviewed(
        self,
        file_reviews: list[FileReview],
        reviewed_filenames: set[str],
    ) -> list[FileReview]:
        return [
            file_review.model_copy(
                update={
                    "status": "reviewed",
                    "reason": "LLM review completed successfully.",
                }
            )
            if file_review.filename in reviewed_filenames
            and file_review.status == "ready"
            else file_review
            for file_review in file_reviews
        ]

    def mark_scanned(
        self,
        file_reviews: list[FileReview],
        scanned_filenames: set[str],
    ) -> list[FileReview]:
        return [
            file_review.model_copy(
                update={
                    "status": "scanned",
                    "reason": (
                        "Static scanner findings were reported; "
                        "LLM analysis was skipped."
                    ),
                }
            )
            if file_review.filename in scanned_filenames
            and file_review.status == "ready"
            else file_review
            for file_review in file_reviews
        ]

    def mark_failed(
        self,
        file_reviews: list[FileReview],
        attempted_filenames: set[str],
        reason: str,
    ) -> list[FileReview]:
        return [
            file_review.model_copy(
                update={"status": "failed", "reason": reason}
            )
            if file_review.filename in attempted_filenames
            and file_review.status == "ready"
            else file_review
            for file_review in file_reviews
        ]
