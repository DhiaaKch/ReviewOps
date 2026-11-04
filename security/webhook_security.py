
import hashlib
import hmac
import os

from fastapi import HTTPException


def verify_github_signature(
    body: bytes,
    signature: str | None,
) -> None:
    secret = os.getenv("GITHUB_WEBHOOK_SECRET")

    if not secret:
        raise HTTPException(
            status_code=500,
            detail="Webhook signature verification is not configured.",
        )

    if not signature or not signature.startswith("sha256="):
        raise HTTPException(
            status_code=401,
            detail="Missing or invalid webhook signature.",
        )

    expected_signature = "sha256=" + hmac.new(
        secret.encode("utf-8"),
        body,
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(expected_signature, signature):
        raise HTTPException(
            status_code=401,
            detail="Invalid webhook signature.",
        )
