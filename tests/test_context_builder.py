from models.pr_context import PRContext
from models.pr_file import PRFile
from models.review_context import ReviewContext
from services.context_builder import ContextBuilder


def make_file(
    filename: str,
    *,
    status: str = "modified",
    patch: str | None = "+change",
    changes: int = 1,
) -> PRFile:
    return PRFile(
        filename=filename,
        status=status,
        additions=changes,
        deletions=0,
        changes=changes,
        patch=patch,
        patch_available=bool(patch),
    )


def make_context(files: list[PRFile]) -> ReviewContext:
    return ReviewContext(
        pr=PRContext(
            owner="octo",
            repo="sample",
            pr_number=1,
            base_branch="main",
            head_branch="feature",
            head_sha="a" * 40,
        ),
        title="Test PR",
        files=files,
    )


def test_context_selection_tracks_removed_and_unselected_files() -> None:
    builder = ContextBuilder()
    builder.MAX_FILES = 1
    context = make_context(
        [
            make_file("removed.py", status="removed"),
            make_file("selected.py"),
            make_file("unselected.py", patch=None),
        ]
    )

    result = builder.build(context)

    assert [file.filename for file in result.files] == ["selected.py"]
    assert result.coverage is not None
    assert result.coverage.total_files == 3
    assert result.coverage.files_not_selected == 2
    assert [review.status for review in result.file_reviews] == [
        "skipped",
        "ready",
        "skipped",
    ]


def test_context_builder_truncates_long_patches_to_limit() -> None:
    builder = ContextBuilder()
    context = make_context([make_file("large.py", patch="x" * 13_000)])

    result = builder.build(context)

    assert result.files[0].patch_truncated is True
    assert len(result.files[0].patch or "") == builder.MAX_PATCH_CHARS


def test_context_builder_marks_patchless_selected_files_unsupported() -> None:
    result = ContextBuilder().build(
        make_context([make_file("binary.png", patch=None)])
    )

    assert result.file_reviews[0].status == "unsupported"
