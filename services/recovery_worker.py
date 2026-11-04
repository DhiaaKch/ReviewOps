import logging

from database import SessionLocal
from models.finding_fingerprint_db import FindingFingerprintDB
from repositories.finding_fingerprint_repository import (
    FindingFingerprintRepository,
)


logger = logging.getLogger(__name__)


class RecoveryWorker:
    def __init__(
        self,
        finding_repository: FindingFingerprintRepository,
    ) -> None:
        self.finding_repository = finding_repository

    async def find_recovery_candidates(
        self,
        limit: int = 100,
    ) -> list[FindingFingerprintDB]:
        if limit < 0:
            raise ValueError("limit must be non-negative")
        async with SessionLocal() as session:
            candidates = (
                await self.finding_repository.find_recovery_candidates(
                    session=session,
                    limit=limit,
                )
            )
        logger.info("Found %d finding recovery candidates", len(candidates))
        return candidates
