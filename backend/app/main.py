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
from backend.app.assistant.providers import BedrockConverseProvider, MockLLMProvider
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


def bedrock_provider(config: Mapping[str, str], client=None) -> BedrockConverseProvider:
    """Bedrock Converse from explicit configuration (gate G05); nothing is defaulted."""
    guardrail = None
    if config.get("BEDROCK_GUARDRAIL_ID"):
        guardrail = {"guardrailIdentifier": config["BEDROCK_GUARDRAIL_ID"],
                     "guardrailVersion": config.get("BEDROCK_GUARDRAIL_VERSION", "DRAFT")}  # fmt: skip
    return BedrockConverseProvider(config.get("BEDROCK_MODEL_ID", ""), config.get("AWS_REGION", ""),
                                   client=client, guardrail=guardrail)  # fmt: skip


def create_app(environment: Mapping[str, str] | None = None, llm=None, store=None) -> FastAPI:
    config = dict(os.environ if environment is None else environment)
    mode = config.get("FINOPS_MODE", "local")
    aws_flag = config.get("FINOPS_AWS_ENABLED", "false").lower()
    cloud = aws_flag == "true"
    provider = config.get("FINOPS_LLM_PROVIDER", "mock")
    # Anything but an explicit "false" (a typo included) is not a valid local configuration.
    local_valid = mode == "local" and aws_flag == "false" and provider == "mock"
    # Hosted demonstration: only with AWS explicitly enabled and a token on every data route.
    hosted_valid = (
        mode == "aws-demo"
        and cloud
        and config.get("FINOPS_AUTH_MODE", "required") == "required"
        and provider in {"mock", "bedrock"}
    )

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        application.state.started = True
        logger.info(json.dumps({"event": "startup", "local_configuration_valid": local_valid,
                                "hosted_configuration_valid": hosted_valid}))  # fmt: skip
        # Verifying every snapshot hash takes seconds on a bind mount: do it once now, in
        # the background, so the first user request does not hit the proxy timeout.
        threading.Thread(target=_warm, args=(application.state.store,), daemon=True).start()
        try:
            yield
        finally:
            application.state.started = False
            logger.info(json.dumps({"event": "shutdown"}))

    settings = Settings.from_env(config)
    # The interactive documentation is a local convenience; it is not served when a token
    # is required, so nothing but /health answers an unauthenticated caller.
    open_docs = settings.auth_mode == "local-demo"
    application = FastAPI(
        title="FinOps Autopilot local API",
        lifespan=lifespan,
        docs_url="/docs" if open_docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if open_docs else None,
    )
    application.state.started = False
    application.state.settings = settings
    application.state.tokens = load_tokens(settings.tokens_path, settings.tokens_json)
    if store is None and settings.store == "athena":
        from backend.app.services import athena

        store = athena.build(settings)
    application.state.store = store or Store(settings)
    application.state.sessions = Sessions()
    # Local mode always uses the deterministic mock. Bedrock is built only for a valid hosted
    # configuration; a missing model or region stops the start instead of falling back.
    if llm is None and hosted_valid and provider == "bedrock":
        llm = bedrock_provider(config)
    application.state.llm = llm or MockLLMProvider()
    application.include_router(router)

    @application.get("/health/live")
    async def live() -> dict[str, str]:
        return {"status": "alive"}

    @application.get("/health/ready")
    async def ready() -> JSONResponse:
        if not application.state.started:
            return JSONResponse({"status": "not_ready", "reason": "not_started"}, status_code=503)
        if not (local_valid or hosted_valid):
            return JSONResponse(
                {"status": "not_ready", "reason": "local_configuration_required"}, status_code=503
            )
        return JSONResponse({"status": "ready", "mode": mode, "cloud_enabled": cloud})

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
