"""Local configuration and requester identity. No cloud client is created here."""

import hmac
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from fastapi import HTTPException, Request


@dataclass(frozen=True)
class Settings:
    curated_root: str | None
    curated_run_id: str | None
    ml_root: str | None
    ml_run_id: str | None
    recommendations_path: str | None
    data_source: str
    adapter: str
    roles: tuple[str, ...]
    currency: str
    cost_basis: str
    as_of: date | None
    auth_mode: str
    tokens_path: str | None
    llm_provider: str
    # Same document as the token file, injected by the runtime (ECS secret). Never logged.
    tokens_json: str | None = field(default=None, repr=False)
    # Hosted mode only: where CURATED is read (duckdb locally, athena on AWS).
    store: str = "duckdb"
    region: str | None = None
    athena_workgroup: str | None = None
    athena_database: str | None = None

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Settings":
        as_of = env.get("FINOPS_AS_OF")
        # Fail closed: without an explicit choice every data route needs a bearer token.
        mode = env.get("FINOPS_AUTH_MODE", "required")
        if mode not in {"local-demo", "required"}:
            raise ValueError("FINOPS_AUTH_MODE must be local-demo or required")
        local = (
            env.get("FINOPS_MODE", "local") == "local"
            and env.get("FINOPS_AWS_ENABLED", "false").lower() == "false"
        )
        if mode == "local-demo" and not local:
            raise ValueError("FINOPS_AUTH_MODE=local-demo is only allowed with FINOPS_MODE=local")
        store = env.get("FINOPS_STORE", "duckdb")
        if store not in {"duckdb", "athena"} or (store == "athena" and local):
            raise ValueError("FINOPS_STORE must be duckdb, or athena outside local mode")
        return cls(
            curated_root=env.get("FINOPS_CURATED_ROOT") or None,
            curated_run_id=env.get("FINOPS_CURATED_RUN_ID") or None,
            ml_root=env.get("FINOPS_ML_ROOT") or None,
            ml_run_id=env.get("FINOPS_ML_RUN_ID") or None,
            recommendations_path=env.get("FINOPS_RECOMMENDATIONS_PATH") or None,
            data_source=env.get("FINOPS_DATA_SOURCE", "synthetic"),
            adapter=env.get("FINOPS_ADAPTER", "synthetic"),
            roles=tuple(env.get("FINOPS_ROLES", "train,validation,test").split(",")),
            currency=env.get("FINOPS_CURRENCY", "USD"),
            cost_basis=env.get("FINOPS_COST_BASIS") or "unblended",
            as_of=date.fromisoformat(as_of) if as_of else None,
            auth_mode=mode,
            tokens_path=env.get("FINOPS_API_TOKENS_FILE") or None,
            tokens_json=env.get("FINOPS_API_TOKENS_JSON") or None,
            store=store,
            region=env.get("AWS_REGION") or None,
            athena_workgroup=env.get("FINOPS_ATHENA_WORKGROUP") or None,
            athena_database=env.get("FINOPS_ATHENA_DATABASE") or None,
            llm_provider=env.get("FINOPS_LLM_PROVIDER", "mock"),
        )


@dataclass(frozen=True)
class Principal:
    """Who is asking. `accounts` empty means every account of the configured source."""

    user: str
    accounts: tuple[str, ...] = ()


DEMO_PRINCIPAL = Principal("local-demo")


def load_tokens(path: str | None, document: str | None = None) -> dict[str, Principal]:
    """Token file or inline document: {"<token>": {"user": "...", "accounts": ["*"] | [...]}}."""
    if path and document:
        raise ValueError("set FINOPS_API_TOKENS_FILE or FINOPS_API_TOKENS_JSON, not both")
    if not path and not document:
        return {}
    raw = json.loads(document or Path(path).read_text(encoding="utf-8"))
    tokens = {}
    for token, entry in raw.items():
        accounts = entry["accounts"]
        if len(token) < 24 or not isinstance(accounts, list) or not accounts:
            raise ValueError("API tokens need 24+ characters and an explicit account list")
        tokens[token] = Principal(entry["user"], () if accounts == ["*"] else tuple(accounts))
    return tokens


def principal(request: Request) -> Principal:
    """Bearer token -> principal. Without a token only local-demo mode lets a request in."""
    state = request.app.state
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        supplied = header[7:].strip()
        for token, who in state.tokens.items():
            if hmac.compare_digest(token, supplied):
                return who
        raise HTTPException(401, {"error": "unauthorized", "reason": "unknown token"})
    if state.settings.auth_mode == "local-demo":
        return DEMO_PRINCIPAL
    raise HTTPException(401, {"error": "unauthorized", "reason": "bearer token required"})
