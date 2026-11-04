
from sqlalchemy.ext.asyncio import AsyncSession

from models.review_execution import ReviewExecution
from models.review_execution_db import ReviewExecutionDB


class ReviewExecutionRepository:

    async def save(
        self,
        session: AsyncSession,
        execution: ReviewExecution,
    ) -> int:

        record = ReviewExecutionDB(
            repository=execution.repository,
            pr_number=execution.pr_number,
            head_sha=execution.head_sha,
            status=execution.status,
            execution_data=execution.model_dump(mode="json"),
            started_at=execution.started_at,
            finished_at=execution.finished_at,
        )

        session.add(record)

        await session.commit()
        await session.refresh(record)

        return record.id

    async def update(
        self,
        session: AsyncSession,
        execution_id: int,
        execution: ReviewExecution,
    ) -> None:
        record = await session.get(ReviewExecutionDB, execution_id)
        if record is None:
            raise ValueError(f"Review execution {execution_id} not found")

        record.status = execution.status
        record.execution_data = execution.model_dump(mode="json")
        record.finished_at = execution.finished_at
        await session.commit()
