"""Local FinOps API. No cloud client is created unless explicitly enabled (gates G04/G05)."""

import json
import logging
import os
import threading
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from backend.app.api import router
from backend.app.assistant.chat import Sessions
from backend.app.assistant.providers import MockLLMProvider
from backend.app.core.config import Settings, load_tokens
from backend.app.services.store import DataUnavailable, Store

logger = logging.getLogger("uvicorn.error")


def _warm(store: Store) -> None:
    for name, load in (("curated", store.default_as_of), ("ml", store.ml)):
        try:
            load()
            logger.info(json.dumps({"event": "warmup", "source": name, "status": "ok"}))
        except DataUnavailable as exc:
            logger.info(json.dumps({"event": "warmup", "source": name, "status": str(exc)}))


def create_app(environment: Mapping[str, str] | None = None, llm=None) -> FastAPI:
    config = dict(os.environ if environment is None else environment)
    local_valid = (
        config.get("FINOPS_MODE", "local") == "local"
        and config.get("FINOPS_AWS_ENABLED", "false").lower() == "false"
        and config.get("FINOPS_LLM_PROVIDER", "mock") == "mock"
    )

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        application.state.started = True
        logger.info(json.dumps({"event": "startup", "local_configuration_valid": local_valid}))
        # Verifying every snapshot hash takes seconds on a bind mount: do it once now, in
        # the background, so the first user request does not hit the proxy timeout.
        threading.Thread(target=_warm, args=(application.state.store,), daemon=True).start()
        try:
            yield
        finally:
            application.state.started = False
            logger.info(json.dumps({"event": "shutdown"}))

    application = FastAPI(title="FinOps Autopilot local API", lifespan=lifespan)
    application.state.started = False
    settings = Settings.from_env(config)
    application.state.settings = settings
    application.state.tokens = load_tokens(settings.tokens_path)
    application.state.store = Store(settings)
    application.state.sessions = Sessions()
    # Local mode always uses the deterministic mock; Bedrock needs its own approved wiring.
    application.state.llm = llm or MockLLMProvider()
    application.include_router(router)

    @application.get("/health/live")
    async def live() -> dict[str, str]:
        return {"status": "alive"}

    @application.get("/health/ready")
    async def ready() -> JSONResponse:
        if not application.state.started:
            return JSONResponse({"status": "not_ready", "reason": "not_started"}, status_code=503)
        if not local_valid:
            return JSONResponse(
                {"status": "not_ready", "reason": "local_configuration_required"}, status_code=503
            )
        return JSONResponse({"status": "ready", "mode": "local", "cloud_enabled": False})

    @application.get("/health/data")
    def data() -> JSONResponse:
        """Pipeline freshness: reports whether CURATED and ML outputs are readable."""
        store = application.state.store
        status = {"curated": "ok", "ml": "ok"}
        try:
            status["as_of"] = store.default_as_of().isoformat()
        except DataUnavailable as exc:
            status["curated"] = str(exc)
        try:
            status["forecast_generated_at"] = store.ml()["summary"]["generated_at"]
        except DataUnavailable as exc:
            status["ml"] = str(exc)
        healthy = status["curated"] == "ok" and status["ml"] == "ok"
        return JSONResponse(status, status_code=200 if healthy else 503)

    return application


app = create_app()
