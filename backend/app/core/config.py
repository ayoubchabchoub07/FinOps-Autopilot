"""Local configuration and requester identity. No cloud client is created here."""

import hmac
import json
from collections.abc import Mapping
from dataclasses import dataclass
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

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Settings":
        as_of = env.get("FINOPS_AS_OF")
        mode = env.get("FINOPS_AUTH_MODE", "local-demo")
        if mode not in {"local-demo", "required"}:
            raise ValueError("FINOPS_AUTH_MODE must be local-demo or required")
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
            llm_provider=env.get("FINOPS_LLM_PROVIDER", "mock"),
        )


@dataclass(frozen=True)
class Principal:
    """Who is asking. `accounts` empty means every account of the configured source."""

    user: str
    accounts: tuple[str, ...] = ()


DEMO_PRINCIPAL = Principal("local-demo")


def load_tokens(path: str | None) -> dict[str, Principal]:
    """Token file: {"<token>": {"user": "...", "accounts": ["*"] | ["id", ...]}}."""
    if not path:
        return {}
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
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
