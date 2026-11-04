import hashlib
import hmac


def is_valid_github_signature(
    secret: str,
    signature: str | None,
    body: bytes,
) -> bool:
    if not signature or not signature.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(
        secret.encode("utf-8"),
        body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature)
