from types import SimpleNamespace
from typing import Any

import pytest

from services.semantic_deduplicator import SemanticDeduplicator


class _Vector:
    def tolist(self) -> list[float]:
        return [0.0] * SemanticDeduplicator.VECTOR_SIZE


class _Encoder:
    def __init__(self) -> None:
        self.texts: list[str] = []

    def encode(
        self,
        text: str,
        *,
        normalize_embeddings: bool,
    ) -> _Vector:
        assert normalize_embeddings is True
        self.texts.append(text)
        return _Vector()


class _Client:
    def __init__(self) -> None:
        self.payloads: list[dict[str, Any]] = []
        self.points: list[Any] = []
        self.closed = False

    def collection_exists(self, collection: str) -> bool:
        assert collection == "reviewops_findings"
        return True

    def query_points(self, **kwargs: Any) -> Any:
        self.query = kwargs
        return SimpleNamespace(points=self.points)

    def upsert(self, **kwargs: Any) -> None:
        self.payloads.extend(
            point.payload for point in kwargs["points"]
        )

    def close(self) -> None:
        self.closed = True


def _finding(**overrides: Any) -> dict[str, Any]:
    finding = {
        "fingerprint": "fingerprint-1",
        "file": "src/app.py",
        "rule_id": "python.sql-injection",
        "title": "Possible SQL injection",
        "description": "Untrusted input reaches a SQL query.",
    }
    finding.update(overrides)
    return finding


def test_record_published_and_find_duplicate_in_same_scope() -> None:
    client = _Client()
    encoder = _Encoder()
    deduplicator = SemanticDeduplicator(client=client, encoder=encoder)
    finding = _finding()

    deduplicator.record_published(
        repository="owner/repository",
        pr_number=42,
        finding=finding,
    )
    client.points = [
        SimpleNamespace(
            id=client.payloads[0]["fingerprint"],
            score=0.95,
            payload=client.payloads[0],
        )
    ]

    duplicate = deduplicator.find_duplicate(
        repository="owner/repository",
        pr_number=42,
        finding=finding,
    )

    assert duplicate is not None
    assert duplicate["score"] == 0.95
    assert duplicate["payload"]["title"] == finding["title"]
    assert client.query["score_threshold"] == 0.92
    assert len(client.query["query_filter"].must) == 3
    assert len(encoder.texts) == 2


def test_finding_without_file_is_not_a_duplicate_candidate() -> None:
    client = _Client()
    deduplicator = SemanticDeduplicator(client=client, encoder=_Encoder())

    assert deduplicator.find_duplicate(
        repository="owner/repository",
        pr_number=42,
        finding=_finding(file=None),
    ) is None
    assert not hasattr(client, "query")


def test_published_record_requires_identity_and_location() -> None:
    deduplicator = SemanticDeduplicator(
        client=_Client(),
        encoder=_Encoder(),
    )

    with pytest.raises(ValueError, match="fingerprint"):
        deduplicator.record_published(
            repository="owner/repository",
            pr_number=42,
            finding=_finding(fingerprint=""),
        )

    with pytest.raises(ValueError, match="file"):
        deduplicator.record_published(
            repository="owner/repository",
            pr_number=42,
            finding=_finding(file=""),
        )


def test_close_closes_qdrant_client() -> None:
    client = _Client()
    deduplicator = SemanticDeduplicator(client=client, encoder=_Encoder())

    deduplicator.close()

    assert client.closed is True
