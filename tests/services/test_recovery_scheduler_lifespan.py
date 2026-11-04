import asyncio
import importlib


def test_fastapi_lifespan_cancels_recovery_scheduler(
    monkeypatch,
) -> None:
    async def run_test() -> None:
        monkeypatch.setenv("GITHUB_TOKEN", "test-token")
        monkeypatch.setenv("LLM_API_KEY", "test-key")
        main_module = importlib.import_module("main")

        class _Connection:
            async def run_sync(self, operation) -> None:
                return None

        class _Begin:
            async def __aenter__(self) -> _Connection:
                return _Connection()

            async def __aexit__(self, *args: object) -> None:
                return None

        class _Engine:
            def begin(self) -> _Begin:
                return _Begin()

            async def dispose(self) -> None:
                return None

        started = asyncio.Event()
        cancelled = asyncio.Event()

        class _Scheduler:
            async def run_forever(self) -> None:
                started.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    cancelled.set()

        class _LLMService:
            async def close(self) -> None:
                return None

        monkeypatch.setattr(main_module, "engine", _Engine())
        monkeypatch.setattr(main_module, "llm_service", _LLMService())
        monkeypatch.setattr(main_module, "recovery_scheduler", _Scheduler())

        async with main_module.lifespan(main_module.app):
            await asyncio.wait_for(started.wait(), timeout=1)

        assert cancelled.is_set()

    asyncio.run(run_test())
