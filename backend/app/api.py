"""HTTP routes. Every data response states its provenance; errors never contain figures."""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from backend.app.assistant import chat as chat_service
from backend.app.core.config import Principal, principal
from backend.app.services import finops
from backend.app.services.store import DataUnavailable

router = APIRouter()
Who = Annotated[Principal, Depends(principal)]
Name = Annotated[str | None, Query(max_length=80)]
Page = Annotated[int, Query(ge=1, le=10_000)]


def _respond(request: Request, build):
    store = request.app.state.store
    try:
        return {"data": build(store), "meta": {"provenance": finops.provenance(store)}}
    except finops.Forbidden as exc:
        return JSONResponse({"error": "unauthorized", "reason": str(exc)}, status_code=403)
    except DataUnavailable as exc:
        return JSONResponse({"error": "data_unavailable", "reason": str(exc)}, status_code=503)
    except ValueError as exc:
        return JSONResponse({"error": "invalid_request", "reason": str(exc)[:200]}, status_code=422)


@router.get("/meta")
def meta(request: Request, who: Who):
    return _respond(request, lambda store: finops.meta(store, who))


@router.get("/kpis/overview")
def overview(request: Request, who: Who, as_of: date | None = None):
    return _respond(request, lambda store: finops.overview(store, who, as_of))


@router.get("/costs")
def costs(request: Request, who: Who, start: date, end: date,
          group_by: Literal["day", "service", "account", "day_service"] = "day",
          service: Name = None, account: Name = None, page: Page = 1,
          page_size: Annotated[int, Query(ge=1, le=1000)] = 100):  # fmt: skip
    return _respond(request, lambda store: finops.costs(store, who, start, end, group_by, service,
                                                        account, page, page_size))  # fmt: skip


@router.get("/forecast")
def forecast(request: Request, who: Who, service: Name = None, account: Name = None):
    return _respond(request, lambda store: finops.forecast(store, who, service, account))


@router.get("/anomalies")
def anomalies(request: Request, who: Who, start: date | None = None, end: date | None = None,
              service: Name = None, account: Name = None,
              status: Literal["open", "acknowledged", "resolved"] | None = None, page: Page = 1,
              page_size: Annotated[int, Query(ge=1, le=200)] = 50):  # fmt: skip
    return _respond(request, lambda store: finops.anomalies(store, who, start, end, service,
                                                            account, status, page, page_size))  # fmt: skip


@router.get("/budgets")
def budgets(request: Request, who: Who, as_of: date | None = None):
    return _respond(request, lambda store: finops.budgets(store, who, as_of))


@router.get("/resources")
def resources(request: Request, who: Who):
    return _respond(request, lambda store: finops.resources(store, who))


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=chat_service.MAX_QUESTION)
    session_id: str | None = Field(None, pattern=r"^[0-9a-f]{32}$")


@router.post("/chat")
def chat(request: Request, who: Who, body: ChatRequest):
    state = request.app.state
    return chat_service.answer(state.store, state.llm, state.sessions, who, body.question,
                               body.session_id)  # fmt: skip
