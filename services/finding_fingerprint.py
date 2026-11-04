import hashlib
import json

from models.review_finding import ReviewFinding


def finding_fingerprint(finding: ReviewFinding) -> str:
    identity = {
        "description": finding.description.strip(),
        "file": finding.file.strip(),
        "title": finding.title.strip(),
    }
    serialized = json.dumps(identity, sort_keys=True)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()
