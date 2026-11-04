from services.comment_utils import get_commentable_lines


def test_get_commentable_lines_uses_new_file_line_numbers() -> None:
    patch = (
        "@@ -1,2 +1,3 @@\n"
        " context\n"
        "-removed\n"
        "+added\n"
        " context\n"
        "\\ No newline at end of file\n"
    )

    assert get_commentable_lines(patch) == {1, 2, 3}
