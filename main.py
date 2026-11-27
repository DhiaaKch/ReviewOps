import asyncio
import inspect
import json
import logging
import os
from contextlib import asynccontextmanager
from json import JSONDecodeError
from typing import Any, AsyncGenerator

from dotenv import load_dotenv
from fastapi import (
    BackgroundTasks,
    FastAPI,
    HTTPException,
    Request,
    Response,
)
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

load_dotenv()

from database import Base, engine
from database import SessionLocal
from models.finding_fingerprint_db import FindingFingerprintDB
from models.pr_context import PRContext
from models.recovery_health import (
    RecoveryHealthMetrics,
    RecoveryHealthResponse,
)
from repositories.webhook_delivery_repository import (
    WebhookDeliveryRepository,
)
from repositories.finding_fingerprint_repository import (
    FindingFingerprintRepository,
)
from services.context_builder import ContextBuilder
from services.github_client import GitHubClient
from services.llm_service import LLMService
from services.prompt_builder import PromptBuilder
from services.review_service import ReviewService
from services.recovery_scheduler import RecoveryScheduler
from services.recovery_worker import RecoveryWorker
from services.scanner_runner import ScannerRunner
from security.webhook_security import verify_github_signature

import ngrok


async def connect_ngrok() -> None:
    logger = logging.getLogger(__name__)
    if not os.getenv("NGROK_AUTHTOKEN"):
        logger.warning(
            "NGROK_AUTHTOKEN is not set; skipping ngrok tunnel setup."
        )
        return

    port = os.getenv("NGROK_PORT", "8085")
    domain = os.getenv("NGROK_DOMAIN")
    try:
        if domain:
            forwarder = ngrok.forward(
                f"localhost:{port}",
                authtoken_from_env=True,
                domain=domain,
            )
        else:
            forwarder = ngrok.forward(
                f"localhost:{port}",
                authtoken_from_env=True,
            )
        if inspect.isawaitable(forwarder):
            forwarder = await forwarder
        logger.info("ngrok tunnel available at %s", forwarder.url())
    except Exception:
        logger.exception(
            "Could not start ngrok tunnel for localhost:%s",
            port,
        )


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

github_client = GitHubClient()
llm_service = LLMService(
    api_key=(
        os.getenv("LLM_API_KEY")
        or os.getenv("LLM_API")
        or os.getenv("LLM_api")
    )
)
review_service = ReviewService(
    github_client=github_client,
    prompt_builder=PromptBuilder(),
    llm_service=llm_service,
    context_builder=ContextBuilder(),
    scanner_runner=ScannerRunner(github_client),
)
webhook_delivery_repository = WebhookDeliveryRepository()
recovery_scheduler = RecoveryScheduler(
    RecoveryWorker(FindingFingerprintRepository())
)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None, None]:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    if os.getenv("ENABLE_NGROK") == "true":
        await connect_ngrok()
    scheduler_task = asyncio.create_task(recovery_scheduler.run_forever())
    try:
        yield
    finally:
        scheduler_task.cancel()
        try:
            await scheduler_task
        except asyncio.CancelledError:
            pass
        await llm_service.close()
        await engine.dispose()


app = FastAPI(lifespan=lifespan)


@app.get("/")
async def read_root() -> dict[str, str]:
    return {"message": "ReviewOps"}


@app.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "healthy"}


@app.get(
    "/health/recovery",
    response_model=RecoveryHealthResponse,
)
async def recovery_health_check(
    response: Response,
) -> RecoveryHealthResponse:
    scheduler_running = recovery_scheduler.is_running
    metrics = RecoveryHealthMetrics.model_validate(
        recovery_scheduler.metrics.snapshot()
    )
    try:
        async with SessionLocal() as session:
            dead_letter_count = await session.scalar(
                select(func.count())
                .select_from(FindingFingerprintDB)
                .where(FindingFingerprintDB.status == "dead_letter")
            )
    except SQLAlchemyError:
        logger.exception("Could not retrieve recovery health from database")
        response.status_code = 503
        return RecoveryHealthResponse(
            status="unavailable",
            scheduler_running=scheduler_running,
            metrics=metrics,
            dead_letter_count=None,
            last_cycle_at=recovery_scheduler.last_cycle_at,
        )

    normalized_dead_letter_count = dead_letter_count or 0
    status = (
        "degraded"
        if not scheduler_running or normalized_dead_letter_count > 0
        else "healthy"
    )
    return RecoveryHealthResponse(
        status=status,
        scheduler_running=scheduler_running,
        metrics=metrics,
        dead_letter_count=normalized_dead_letter_count,
        last_cycle_at=recovery_scheduler.last_cycle_at,
    )


@app.post("/webhook")
async def github_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
 

    body = await request.body()
    
    verify_github_signature(
    body=body,
    signature=request.headers.get("X-Hub-Signature-256"),
    )
    
    event_type = request.headers.get("X-GitHub-Event")
    delivery_id = request.headers.get("X-GitHub-Delivery")
    if not event_type or not delivery_id:
        raise HTTPException(
            status_code=400,
            detail="Missing GitHub event or delivery headers.",
        )
    if event_type != "pull_request":
        return {
            "status": "ignored",
            "reason": "not_pull_request",
            "event": event_type,
        }

    try:
        payload = json.loads(body)
    except JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON payload.") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Invalid webhook payload.")

    action = payload.get("action")
    if action not in {"opened", "reopened", "synchronize", "ready_for_review"}:
        return {
            "status": "ignored",
            "reason": "unsupported_pull_request_action",
            "action": action,
        }

    pull_request = payload.get("pull_request")
    repository = payload.get("repository")
    if not isinstance(pull_request, dict) or not isinstance(repository, dict):
        raise HTTPException(
            status_code=400,
            detail="Pull request or repository data is missing.",
        )
    owner_data = repository.get("owner")
    owner = owner_data.get("login") if isinstance(owner_data, dict) else None
    if not owner:
        owner = owner_data.get("name") if isinstance(owner_data, dict) else None
    base = pull_request.get("base")
    head = pull_request.get("head")
    if not isinstance(base, dict) or not isinstance(head, dict):
        raise HTTPException(
            status_code=400,
            detail="Pull request branch data is missing.",
        )

    try:
        pr_context = PRContext(
            owner=owner,
            repo=repository.get("name"),
            pr_number=pull_request.get("number"),
            base_branch=base.get("ref"),
            head_branch=head.get("ref"),
            head_sha=head.get("sha"),
        )
    except ValidationError as exc:
        raise HTTPException(
            status_code=400,
            detail="Pull request data is incomplete or invalid.",
        ) from exc

    try:
        async with SessionLocal() as session:
            is_new = await webhook_delivery_repository.register_if_new(
                session=session,
                delivery_id=delivery_id,
            )
    except SQLAlchemyError as exc:
        logger.exception(
            "Could not register GitHub webhook delivery %s",
            delivery_id,
        )
        raise HTTPException(
            status_code=503,
            detail="Webhook delivery could not be recorded; retry the event.",
        ) from exc
    if not is_new:
        return {"status": "ignored", "reason": "duplicate_delivery"}

    background_tasks.add_task(
        request.app.state.review_service.review_pull_request,
        pr_context,
        delivery_id,
    )
    return {
        "status": "accepted",
        "action": action,
        "repository": f"{pr_context.owner}/{pr_context.repo}",
        "pull_request": pr_context.pr_number,
    }


app.state.review_service = review_service
