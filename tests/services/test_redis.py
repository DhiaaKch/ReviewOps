
import asyncio

from services.redis_client import create_redis_client


async def main() -> None:
    redis = create_redis_client()

    try:
        response = await redis.ping()
        print(f"Redis connection successful: {response}")

        await redis.set("reviewops:healthcheck", "ok", ex=30)
        value = await redis.get("reviewops:healthcheck")

        print(f"Redis read/write successful: {value}")
    finally:
        await redis.aclose()


if __name__ == "__main__":
    asyncio.run(main())
