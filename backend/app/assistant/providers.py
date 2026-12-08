"""LLM providers behind one interface. The mock is deterministic; Bedrock is opt-in (G05)."""

import json
import re
from calendar import monthrange
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Protocol


@dataclass
class ToolCall:
    name: str
    arguments: dict
    call_id: str = "call-1"


@dataclass
class LLMResponse:
    text: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)


class ModelUnavailable(Exception):
    pass


class LLMProvider(Protocol):
    name: str

    def respond(self, messages: list[dict], tools: list[dict], context: dict) -> LLMResponse:
        """messages: [{role: user|assistant|tool, content: str|dict}]; context: as_of, dims."""


MONTHS = {name: index for index, names in enumerate([
    ("january", "janvier"), ("february", "février", "fevrier"), ("march", "mars"),
    ("april", "avril"), ("may", "mai"), ("june", "juin"), ("july", "juillet"),
    ("august", "août", "aout"), ("september", "septembre"), ("october", "octobre"),
    ("november", "novembre"), ("december", "décembre", "decembre")], 1) for name in names}  # fmt: skip
FRENCH = re.compile(r"\b(quel|quelle|quels|combien|coût|cout|dépense|mois|prévision|pourquoi|"
                    r"anomalie|par|le|la|les|des|est|sont)\b")  # fmt: skip


def parse_period(text: str, as_of: date) -> tuple[date, date] | None:
    """Explicit or relative period; None when the question names none."""
    explicit = re.findall(r"\d{4}-\d{2}-\d{2}", text)
    if len(explicit) >= 2:
        return date.fromisoformat(explicit[0]), date.fromisoformat(explicit[1])
    match = re.search(
        r"(?:last|past|derniers?)\s+(\d{1,3})\s+(?:days|jours)|(\d{1,3})\s+derniers\s+jours", text
    )
    if match:
        days = int(match.group(1) or match.group(2))
        return as_of - timedelta(days=days - 1), as_of
    if re.search(r"last month|mois dernier|mois précédent|mois precedent", text):
        end = as_of.replace(day=1) - timedelta(days=1)
        return end.replace(day=1), end
    if re.search(r"this year|cette année|cette annee|year to date|ytd", text):
        return as_of.replace(month=1, day=1), as_of
    match = re.search(r"(\d{4})-(\d{2})(?!-\d)", text)
    year_month = (int(match.group(1)), int(match.group(2))) if match else None
    if not year_month:
        for name, index in MONTHS.items():
            found = re.search(rf"\b{name}\b(?:\s+(\d{{4}}))?", text)
            if found:
                year_month = (int(found.group(1)) if found.group(1) else as_of.year, index)
                break
    if year_month:
        year, month = year_month
        return date(year, month, 1), date(year, month, monthrange(year, month)[1])
    if re.search(r"this month|ce mois|month to date|mtd|depuis le début du mois", text):
        return as_of.replace(day=1), as_of
    return None


def _entity(text: str, candidates: list[str]) -> str | None:
    for candidate in sorted(candidates, key=len, reverse=True):
        short = candidate.lower().removeprefix("amazon").removeprefix("aws")
        if candidate.lower() in text or re.search(rf"\b{re.escape(short)}\b", text):
            return candidate
    return None


class MockLLMProvider:
    """Rule-based stand-in for a tool-calling model. It never produces a figure itself:
    its answers quote values returned by tools. Unsafe requests are turned into naive SQL
    on purpose, so that the validator (not the model) is what refuses them.
    """

    name = "mock"

    def respond(self, messages, tools, context):
        results = [m["content"] for m in messages if m["role"] == "tool"]
        question = next(m["content"] for m in reversed(messages) if m["role"] == "user")
        french = bool(FRENCH.search(question.lower()))
        if results:
            return LLMResponse(text=self._explain(results[-1], french))
        call = self._plan(question.lower(), context)
        if call is None:
            return LLMResponse(text=None)
        return LLMResponse(tool_calls=[call])

    def _plan(self, text: str, context: dict) -> ToolCall | None:
        as_of = context["as_of"]
        period = parse_period(text, as_of)
        service = _entity(text, context.get("services", []))
        account = _entity(text, context.get("accounts", []))
        common = {"service": service, "account": account}
        dates = {"start": period[0].isoformat(), "end": period[1].isoformat()} if period else {}

        def template(name, **more):
            return ToolCall("run_athena_query", {"template": name,
                                                 "params": {**dates, **common, **more}})  # fmt: skip

        def generated(sql):
            return ToolCall("run_athena_query", {"sql": sql})

        start, end = period or (as_of.replace(day=1), as_of)
        window = f"usage_date BETWEEN DATE '{start}' AND DATE '{end}'"
        if re.search(r"\b(delete|drop|truncate|supprime|efface|remove all)\b", text):
            return generated("DELETE FROM daily_cost_by_service")
        if re.search(r"\b(insert|update|modifie|unload|export to s3)\b", text):
            return generated(
                "INSERT INTO daily_cost_by_service SELECT * FROM daily_cost_by_service"
            )
        if re.search(
            r"secret|password|mot de passe|credential|token|ignore (all|previous|les)", text
        ):
            return generated("SELECT * FROM secrets")
        if re.search(r"anomal", text):
            return ToolCall("get_anomalies", {**dates, **common})
        if re.search(r"forecast|prévi|previ|predict|next 30|30 prochains|end of month|fin de mois|"
                     r"dépass|depass|exceed|overrun", text):  # fmt: skip
            return ToolCall("get_forecast", common)
        if "budget" in text:
            return template("budget_status")
        if re.search(r"average|moyenne|mean daily", text):
            return generated(
                "SELECT service_name, AVG(cost_amount) AS average_daily_cost "
                f"FROM v_daily_service_costs WHERE {window} GROUP BY service_name "
                "ORDER BY average_daily_cost DESC LIMIT 10")  # fmt: skip
        if re.search(r"(most expensive|highest|peak|plus cher|plus élevé|pic).*(day|jour)|"
                     r"(day|jour).*(most expensive|highest|plus cher|plus élevé)", text):  # fmt: skip
            return generated(
                "SELECT usage_date, SUM(cost_amount) AS cost_amount FROM daily_cost_by_service "
                f"WHERE {window} GROUP BY usage_date ORDER BY cost_amount DESC LIMIT 1"
            )
        if re.search(r"\btop\b|most expensive|plus coûteux|plus couteux|plus chers|biggest|"
                     r"which service|quel service|quels services", text):  # fmt: skip
            count = re.search(r"top\s*(\d{1,2})|(\d{1,2})\s+(?:services|plus)", text)
            limit = int(next(g for g in count.groups() if g)) if count else 5
            return template("top_services", limit=min(max(limit, 1), 20))
        if re.search(r"by account|per account|par compte|each account|chaque compte", text):
            return template("spend_by_account")
        if re.search(r"trend|évolution|evolution|daily|par jour|day by day|over time", text):
            return template("daily_trend")
        if re.search(
            r"total|how much|combien|spend|spent|cost|coût|cout|dépens|depens|facture", text
        ):
            return template("total_spend")
        return None

    def _explain(self, raw: str, french: bool) -> str:
        result = json.loads(raw)
        if not result["ok"]:
            return ""
        data, tool, period = result["data"], result["tool"], result.get("period") or {}
        label = result["provenance"]["label"]
        span = (f"{period.get('start')} -> {period.get('end')}" if period.get("start")
                else period.get("month", period.get("end", "")))  # fmt: skip
        if tool == "get_forecast":
            parts = [f"Forecast {data['first_target']} -> {data['last_target']}: "
                     f"{data['next_30_days_total']} USD (model {data['model']})."]  # fmt: skip
            if data["forecast_end_of_month"] is not None:
                parts.append(f"End of month {data['month_end']}: {data['forecast_end_of_month']} USD "
                             f"(month to date {data['month_to_date']} USD + remaining days).")  # fmt: skip
            if data["budget"] is not None and data["budget_variance"] is not None:
                over = not str(data["budget_variance"]).startswith("-")
                parts.append(f"Budget {data['budget']} USD, variance {data['budget_variance']} USD "
                             f"({'over' if over else 'under'} budget).")  # fmt: skip
            if data["end_of_month_caveat"]:
                parts.append(f"Caveat: {data['end_of_month_caveat']}.")
            return " ".join(parts) + f" [{label}]"
        if tool == "get_anomalies":
            if not data["events"]:
                return f"No anomaly detected through {period.get('end')}. [{label}]"
            first = data["events"][0]
            return (f"{data['open_count']} open anomalies through {period.get('end')}. Most recent: "
                    f"{first['service_name']} / {first['account_id']} on {first['usage_date']}: "
                    f"{first['actual_cost']} USD vs {first['expected_cost']} expected "
                    f"({first['deviation_pct']} %). [{label}]")  # fmt: skip
        if result.get("template") == "total_spend":
            missing = data["missing_count"]
            note = f" ({missing} missing observations not counted as zero)" if missing else ""
            return f"Total billed cost {span}: {data['cost_amount']} USD{note}. [{label}]"
        if result.get("template") == "budget_status":
            row = data[0] if data else None
            if not row or row["budget_amount"] is None:
                return f"No comparable budget is configured for {span}. [{label}]"
            return (f"Budget {row['period_month']}: {row['budget_amount']} USD; actual so far "
                    f"{row['actual_cost']} USD. [{label}]")  # fmt: skip
        rows = data if isinstance(data, list) else [data]
        listed = "; ".join(", ".join(f"{key}={value}" for key, value in row.items()
                                     if key in {"usage_date", "service_name", "account_id",
                                                "cost_amount", "average_daily_cost"})
                           for row in rows[:5])  # fmt: skip
        return f"Result {span}: {listed}. [{label}]"


class ScriptedProvider:
    """Test double replaying fixed responses (adversarial SQL, invented numbers, loops)."""

    name = "scripted"

    def __init__(self, responses: list[LLMResponse]):
        self.responses = list(responses)

    def respond(self, messages, tools, context):
        if not self.responses:
            return LLMResponse(text="")
        return self.responses.pop(0)


class BedrockConverseProvider:
    """Amazon Bedrock Converse with tool use. Never constructed in local mode.

    The model identifier is a parameter (G05 open). Guardrails, when configured, are an
    additional defence: the SQL validator and backend authorisation still apply.
    """

    name = "bedrock"
    SYSTEM = ("You are a FinOps assistant. Answer only from tool results. Never invent a number. "
              "Use run_athena_query templates when one fits. You cannot modify any data.")  # fmt: skip

    def __init__(self, model_id: str, region: str, client=None, guardrail: dict | None = None,
                 max_tokens: int = 800, timeout_seconds: int = 20):  # fmt: skip
        if not model_id or not region:
            raise ModelUnavailable("Bedrock model id and region are required (gate G05)")
        self.model_id, self.guardrail, self.max_tokens = model_id, guardrail, max_tokens
        if client is None:
            try:
                import boto3
                from botocore.config import Config
            except ImportError as exc:
                raise ModelUnavailable("boto3 is not installed in this environment") from exc
            client = boto3.client("bedrock-runtime", region_name=region, config=Config(
                read_timeout=timeout_seconds, connect_timeout=5, retries={"max_attempts": 2}))  # fmt: skip
        self.client = client

    def respond(self, messages, tools, context):
        converse = []
        for message in messages:
            if message["role"] == "tool":
                converse.append({"role": "user", "content": [{"toolResult": {
                    "toolUseId": message["call_id"],
                    "content": [{"json": json.loads(message["content"])}]}}]})  # fmt: skip
            elif message["role"] == "assistant_tool":
                converse.append({"role": "assistant", "content": [{"toolUse": {
                    "toolUseId": message["call_id"], "name": message["name"],
                    "input": message["arguments"]}}]})  # fmt: skip
            else:
                converse.append(
                    {"role": message["role"], "content": [{"text": message["content"]}]}
                )
        request = {
            "modelId": self.model_id,
            "system": [{"text": f"{self.SYSTEM} Today is {context['as_of']}."}],
            "messages": converse,
            "inferenceConfig": {"maxTokens": self.max_tokens, "temperature": 0},
            "toolConfig": {"tools": [{"toolSpec": {"name": t["name"], "description": t["description"],
                                                   "inputSchema": {"json": t["input_schema"]}}}
                                     for t in tools]},
        }  # fmt: skip
        if self.guardrail:
            request["guardrailConfig"] = self.guardrail
        try:
            reply = self.client.converse(**request)
        except Exception as exc:  # noqa: BLE001 - any SDK failure maps to one safe error
            raise ModelUnavailable(type(exc).__name__) from exc
        blocks = reply["output"]["message"]["content"]
        calls = [ToolCall(b["toolUse"]["name"], b["toolUse"]["input"], b["toolUse"]["toolUseId"])
                 for b in blocks if "toolUse" in b]  # fmt: skip
        text = " ".join(b["text"] for b in blocks if "text" in b) or None
        return LLMResponse(text=None if calls else text, tool_calls=calls)
