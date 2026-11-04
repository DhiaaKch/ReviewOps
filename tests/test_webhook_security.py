import hashlib
import hmac

from services.webhook_security import is_valid_github_signature


def test_webhook_signature_verification_accepts_matching_digest() -> None:
    secret = "test-secret"
    body = b'{"action":"opened"}'
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()

    assert is_valid_github_signature(secret, f"sha256={digest}", body)


def test_webhook_signature_verification_rejects_wrong_or_missing_digest() -> None:
    body = b'{"action":"opened"}'

    assert not is_valid_github_signature("secret", None, body)
    assert not is_valid_github_signature("secret", "sha256=invalid", body)
    assert not is_valid_github_signature("secret", "sha1=invalid", body)
