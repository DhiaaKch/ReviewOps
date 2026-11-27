import asyncio
import importlib
import logging
from unittest.mock import AsyncMock, Mock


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


def test_ngrok_startup_awaits_listener_before_logging(monkeypatch, caplog) -> None:
    async def run_test() -> None:
        monkeypatch.setenv("GITHUB_TOKEN", "test-token")
        monkeypatch.setenv("LLM_API_KEY", "test-key")
        monkeypatch.setenv("NGROK_AUTHTOKEN", "test-ngrok-token")
        monkeypatch.setenv("NGROK_PORT", "8000")
        monkeypatch.delenv("NGROK_DOMAIN", raising=False)
        main_module = importlib.import_module("main")

        listener = Mock()
        listener.url.return_value = "https://example.ngrok-free.app"
        forward = AsyncMock(return_value=listener)
        monkeypatch.setattr(main_module.ngrok, "forward", forward)

        with caplog.at_level(logging.INFO, logger="main"):
            await main_module.connect_ngrok()

        forward.assert_awaited_once_with(
            "localhost:8000",
            authtoken_from_env=True,
        )
        listener.url.assert_called_once_with()
        assert "https://example.ngrok-free.app" in caplog.text

    asyncio.run(run_test())
