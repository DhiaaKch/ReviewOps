
import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import TypeVar

T = TypeVar("T")

logger = logging.getLogger(__name__)


async def retry_async(
    operation: Callable[[], Awaitable[T]],
    max_attempts: int = 3,
) -> T:
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1")

    for attempt in range(max_attempts):
        try:
            return await operation()

        except Exception:
            logger.warning(
                "Attempt %d/%d failed",
                attempt + 1,
                max_attempts,
                exc_info=True,
            )

            if attempt == max_attempts - 1:
                raise

            await asyncio.sleep(2 ** attempt)

    raise RuntimeError("Unreachable")
