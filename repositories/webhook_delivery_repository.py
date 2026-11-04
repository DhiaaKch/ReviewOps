from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import update

from models.webhook_delivery_db import WebhookDeliveryDB


class WebhookDeliveryRepository:
    async def register_if_new(
        self,
        session: AsyncSession,
        delivery_id: str,
    ) -> bool:
        retry_failed = (
            update(WebhookDeliveryDB)
            .where(
                WebhookDeliveryDB.delivery_id == delivery_id,
                WebhookDeliveryDB.status == "failed",
            )
            .values(
                status="received",
                received_at=datetime.now(timezone.utc),
            )
            .returning(WebhookDeliveryDB.delivery_id)
        )
        result = await session.execute(retry_failed)
        if result.scalar_one_or_none() is not None:
            await session.commit()
            return True

        if await session.get(WebhookDeliveryDB, delivery_id) is not None:
            return False

        session.add(
            WebhookDeliveryDB(delivery_id=delivery_id, status="received")
        )
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            return False
        return True

    async def update_status(
        self,
        session: AsyncSession,
        delivery_id: str,
        status: str,
    ) -> None:
        delivery = await session.get(WebhookDeliveryDB, delivery_id)
        if delivery is None:
            raise ValueError(f"Webhook delivery {delivery_id} not found")
        delivery.status = status
        await session.commit()

    async def mark_processing(
        self,
        session: AsyncSession,
        delivery_id: str,
    ) -> None:
        statement = (
            update(WebhookDeliveryDB)
            .where(WebhookDeliveryDB.delivery_id == delivery_id)
            .values(status="processing")
        )
        await session.execute(statement)
        await session.commit()

    async def mark_completed(
        self,
        session: AsyncSession,
        delivery_id: str,
    ) -> None:
        statement = (
            update(WebhookDeliveryDB)
            .where(WebhookDeliveryDB.delivery_id == delivery_id)
            .values(status="completed")
        )
        await session.execute(statement)
        await session.commit()
