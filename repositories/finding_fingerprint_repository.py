from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from models.finding_fingerprint_db import FindingFingerprintDB


class FindingFingerprintRepository:
    async def exists(
        self,
        session: AsyncSession,
        repository: str,
        pr_number: int,
        fingerprint: str,
    ) -> bool:
        statement = select(FindingFingerprintDB.id).where(
            FindingFingerprintDB.repository == repository,
            FindingFingerprintDB.pr_number == pr_number,
            FindingFingerprintDB.fingerprint == fingerprint,
        )
        result = await session.execute(statement)
        return result.scalar_one_or_none() is not None

    async def save_if_new(
        self,
        session: AsyncSession,
        repository: str,
        pr_number: int,
        fingerprint: str,
    ) -> bool:
        values = {
            "repository": repository,
            "pr_number": pr_number,
            "fingerprint": fingerprint,
        }
        conflict_columns = [
            FindingFingerprintDB.repository,
            FindingFingerprintDB.pr_number,
            FindingFingerprintDB.fingerprint,
        ]
        dialect_name = session.get_bind().dialect.name
        if dialect_name == "postgresql":
            statement = postgresql_insert(FindingFingerprintDB).values(
                **values
            )
        elif dialect_name == "sqlite":
            statement = sqlite_insert(FindingFingerprintDB).values(**values)
        else:
            raise NotImplementedError(
                "Finding fingerprint inserts require PostgreSQL or SQLite."
            )

        statement = statement.on_conflict_do_nothing(
            index_elements=conflict_columns
        )
        result = await session.execute(statement)
        await session.commit()
        return result.rowcount == 1

    async def claim_for_publication(
        self,
        session: AsyncSession,
        repository: str,
        pr_number: int,
        fingerprint: str,
    ) -> bool:
        values = {
            "repository": repository,
            "pr_number": pr_number,
            "fingerprint": fingerprint,
            "status": "pending",
        }
        dialect_name = session.get_bind().dialect.name
        if dialect_name == "postgresql":
            statement = postgresql_insert(FindingFingerprintDB).values(
                **values
            )
        elif dialect_name == "sqlite":
            statement = sqlite_insert(FindingFingerprintDB).values(**values)
        else:
            raise NotImplementedError(
                "Finding fingerprint inserts require PostgreSQL or SQLite."
            )
        await session.execute(
            statement.on_conflict_do_nothing(
                index_elements=[
                    FindingFingerprintDB.repository,
                    FindingFingerprintDB.pr_number,
                    FindingFingerprintDB.fingerprint,
                ]
            )
        )
        claim = (
            update(FindingFingerprintDB)
            .where(
                FindingFingerprintDB.repository == repository,
                FindingFingerprintDB.pr_number == pr_number,
                FindingFingerprintDB.fingerprint == fingerprint,
                FindingFingerprintDB.status.in_(("pending", "failed")),
            )
            .values(status="publishing")
        )
        result = await session.execute(claim)
        await session.commit()
        return result.rowcount == 1

    async def mark_publishing(
        self,
        session: AsyncSession,
        repository: str,
        pr_number: int,
        fingerprint: str,
    ) -> None:
        await self._set_status(
            session,
            repository,
            pr_number,
            fingerprint,
            "publishing",
        )

    async def mark_publishing_many(
        self,
        session: AsyncSession,
        repository: str,
        pr_number: int,
        fingerprints: list[str],
    ) -> None:
        await self._set_status_many(
            session,
            repository,
            pr_number,
            fingerprints,
            "publishing",
        )

    async def mark_published(
        self,
        session: AsyncSession,
        repository: str,
        pr_number: int,
        fingerprint: str,
        github_comment_id: str | None,
    ) -> None:
        statement = (
            update(FindingFingerprintDB)
            .where(
                FindingFingerprintDB.repository == repository,
                FindingFingerprintDB.pr_number == pr_number,
                FindingFingerprintDB.fingerprint == fingerprint,
            )
            .values(
                status="published",
                github_comment_id=github_comment_id,
            )
        )
        await self._execute_status_update(session, statement)

    async def mark_published_many(
        self,
        session: AsyncSession,
        repository: str,
        pr_number: int,
        fingerprints: list[str],
        github_comment_id: str | None,
    ) -> None:
        await self._set_status_many(
            session,
            repository,
            pr_number,
            fingerprints,
            "published",
            github_comment_id=github_comment_id,
        )

    async def mark_failed(
        self,
        session: AsyncSession,
        repository: str,
        pr_number: int,
        fingerprint: str,
    ) -> None:
        await self._set_status(
            session,
            repository,
            pr_number,
            fingerprint,
            "failed",
        )

    async def mark_failed_many(
        self,
        session: AsyncSession,
        repository: str,
        pr_number: int,
        fingerprints: list[str],
    ) -> None:
        await self._set_status_many(
            session,
            repository,
            pr_number,
            fingerprints,
            "failed",
        )

    async def find_recovery_candidates(
        self,
        session: AsyncSession,
        limit: int,
    ) -> list[FindingFingerprintDB]:
        if limit < 0:
            raise ValueError("limit must be non-negative")
        statement = (
            select(FindingFingerprintDB)
            .where(FindingFingerprintDB.status.in_(("pending", "failed")))
            .order_by(
                FindingFingerprintDB.first_seen_at,
                FindingFingerprintDB.id,
            )
            .limit(limit)
        )
        result = await session.scalars(statement)
        return list(result.all())

    async def _set_status(
        self,
        session: AsyncSession,
        repository: str,
        pr_number: int,
        fingerprint: str,
        status: str,
    ) -> None:
        statement = (
            update(FindingFingerprintDB)
            .where(
                FindingFingerprintDB.repository == repository,
                FindingFingerprintDB.pr_number == pr_number,
                FindingFingerprintDB.fingerprint == fingerprint,
            )
            .values(status=status)
        )
        await self._execute_status_update(session, statement)

    async def _set_status_many(
        self,
        session: AsyncSession,
        repository: str,
        pr_number: int,
        fingerprints: list[str],
        status: str,
        github_comment_id: str | None = None,
    ) -> None:
        if not fingerprints:
            return
        values: dict[str, str | None] = {"status": status}
        if status == "published":
            values["github_comment_id"] = github_comment_id
        statement = (
            update(FindingFingerprintDB)
            .where(
                FindingFingerprintDB.repository == repository,
                FindingFingerprintDB.pr_number == pr_number,
                FindingFingerprintDB.fingerprint.in_(fingerprints),
            )
            .values(**values)
        )
        result = await session.execute(statement)
        if result.rowcount != len(set(fingerprints)):
            await session.rollback()
            raise ValueError("Finding fingerprint records not found")
        await session.commit()

    @staticmethod
    async def _execute_status_update(
        session: AsyncSession,
        statement: object,
    ) -> None:
        result = await session.execute(statement)
        if result.rowcount != 1:
            await session.rollback()
            raise ValueError("Finding fingerprint record not found")
        await session.commit()
