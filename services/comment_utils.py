import re

from models.review_finding import ReviewFinding


SEVERITY_ICON = {
    "low": "🔵",
    "medium": "🟡",
    "high": "🟠",
    "critical": "🔴",
}
HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def finding_to_comment(finding: ReviewFinding) -> dict[str, object]:
    body = (
        f"{SEVERITY_ICON[finding.severity]} "
        f"**{finding.severity.upper()}** · {finding.title}\n\n"
        f"{finding.description}"
    )
    if finding.recommendation:
        body += f"\n\n**Suggestion:** {finding.recommendation}"
    return {
        "path": finding.file,
        "line": finding.line,
        "side": "RIGHT",
        "body": body,
    }


def get_commentable_lines(patch: str) -> set[int]:
    """Return line numbers from the new-file side of visible diff hunks."""
    valid: set[int] = set()
    current_line: int | None = None
    for line in patch.splitlines():
        match = HUNK_RE.match(line)
        if match:
            current_line = int(match.group(1))
            continue
        if current_line is None or line.startswith("\\"):
            continue
        if line.startswith("-"):
            continue
        valid.add(current_line)
        current_line += 1
    return valid
