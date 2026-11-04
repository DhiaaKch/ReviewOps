import asyncio

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from database import Base
from models.webhook_delivery_db import WebhookDeliveryDB
from repositories.webhook_delivery_repository import (
    WebhookDeliveryRepository,
)


def test_failed_webhook_delivery_can_be_retried_once() -> None:
    async def run_test() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            session_factory = async_sessionmaker(
                engine,
                expire_on_commit=False,
            )
            repository = WebhookDeliveryRepository()

            async with session_factory() as session:
                assert await repository.register_if_new(session, "delivery-1")
                await repository.update_status(
                    session,
                    "delivery-1",
                    "failed",
                )

            async with session_factory() as session:
                assert await repository.register_if_new(session, "delivery-1")
                delivery = await session.get(
                    WebhookDeliveryDB,
                    "delivery-1",
                )
                assert delivery is not None
                assert delivery.status == "received"
                assert not await repository.register_if_new(
                    session,
                    "delivery-1",
                )
        finally:
            await engine.dispose()

    asyncio.run(run_test())
