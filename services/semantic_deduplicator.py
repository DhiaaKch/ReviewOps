import os
import uuid
from collections.abc import Mapping
from typing import Any

from qdrant_client import QdrantClient, models
from sentence_transformers import SentenceTransformer


class SemanticDeduplicator:
    VECTOR_SIZE = 384
    SIMILARITY_THRESHOLD = 0.92
    EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"

    def __init__(
        self,
        *,
        client: QdrantClient | None = None,
        encoder: SentenceTransformer | None = None,
    ) -> None:
        self.client = (
            client
            if client is not None
            else QdrantClient(
                url=os.getenv("QDRANT_URL", "http://localhost:6333")
            )
        )
        self.collection = os.getenv(
            "QDRANT_COLLECTION",
            "reviewops_findings",
        )
        if not self.client.collection_exists(self.collection):
            self.client.create_collection(
                collection_name=self.collection,
                vectors_config=models.VectorParams(
                    size=self.VECTOR_SIZE,
                    distance=models.Distance.COSINE,
                ),
            )
        self.encoder = (
            encoder
            if encoder is not None
            else SentenceTransformer(self.EMBEDDING_MODEL)
        )

    @staticmethod
    def _point_id(fingerprint: str) -> str:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, fingerprint))

    @staticmethod
    def _required_text(finding: Mapping[str, Any], key: str) -> str:
        value = finding.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Finding must include a non-empty {key!r}.")
        return value.strip()

    @classmethod
    def _text(cls, finding: Mapping[str, Any]) -> str:
        return "\n".join(
            str(finding.get(key, "")).strip()
            for key in ("rule_id", "title", "description")
        )

    def find_duplicate(
        self,
        *,
        repository: str,
        pr_number: int,
        finding: Mapping[str, Any],
    ) -> dict[str, Any] | None:
        if not isinstance(repository, str) or not repository.strip():
            raise ValueError("Repository must be a non-empty string.")
        if (
            not isinstance(pr_number, int)
            or isinstance(pr_number, bool)
            or pr_number < 1
        ):
            raise ValueError("Pull request number must be positive.")
        repository = repository.strip()
        file_path = finding.get("file")
        if not isinstance(file_path, str) or not file_path.strip():
            return None

        vector = self.encoder.encode(
            self._text(finding),
            normalize_embeddings=True,
        ).tolist()
        result = self.client.query_points(
            collection_name=self.collection,
            query=vector,
            query_filter=models.Filter(
                must=[
                    models.FieldCondition(
                        key="repository",
                        match=models.MatchValue(value=repository),
                    ),
                    models.FieldCondition(
                        key="pr_number",
                        match=models.MatchValue(value=pr_number),
                    ),
                    models.FieldCondition(
                        key="file",
                        match=models.MatchValue(value=file_path.strip()),
                    ),
                ]
            ),
            score_threshold=self.SIMILARITY_THRESHOLD,
            limit=1,
            with_payload=True,
        )

        if not result.points:
            return None

        point = result.points[0]
        return {
            "point_id": str(point.id),
            "score": point.score,
            "payload": point.payload or {},
        }

    def record_published(
        self,
        *,
        repository: str,
        pr_number: int,
        finding: Mapping[str, Any],
    ) -> None:
        if not isinstance(repository, str) or not repository.strip():
            raise ValueError("Repository must be a non-empty string.")
        if (
            not isinstance(pr_number, int)
            or isinstance(pr_number, bool)
            or pr_number < 1
        ):
            raise ValueError("Pull request number must be positive.")
        repository = repository.strip()

        fingerprint = self._required_text(finding, "fingerprint")
        file_path = self._required_text(finding, "file")
        title = self._required_text(finding, "title")
        description = self._required_text(finding, "description")
        rule_id = str(finding.get("rule_id", "")).strip()
        vector = self.encoder.encode(
            self._text(finding),
            normalize_embeddings=True,
        ).tolist()

        self.client.upsert(
            collection_name=self.collection,
            points=[
                models.PointStruct(
                    id=self._point_id(fingerprint),
                    vector=vector,
                    payload={
                        "fingerprint": fingerprint,
                        "repository": repository,
                        "pr_number": pr_number,
                        "file": file_path,
                        "rule_id": rule_id,
                        "title": title,
                        "description": description,
                    },
                )
            ],
            wait=True,
        )

    def close(self) -> None:
        self.client.close()
